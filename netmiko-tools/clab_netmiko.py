#!/usr/bin/env python3
"""Read and change the FRR routers of a running containerlab lab with Netmiko.

The routers have no SSH server, so Netmiko logs in to the OrbStack VM that hosts
the lab and opens the router's vtysh from there:

    Mac --SSH--> OrbStack VM "clab" --docker exec--> vtysh on the router

Command line (from the Mac):
    ./clab_netmiko.py nodes
    ./clab_netmiko.py show   -n N1,N4 "show isis neighbor"
    ./clab_netmiko.py config -n N1 "interface eth4" "isis metric 5000"
    ./clab_netmiko.py ping       -n N1 N20
    ./clab_netmiko.py traceroute -n N1 N20

From Python:
    from clab_netmiko import connect
    with connect("N1") as r:
        print(r.send_command("show ip route isis"))
        r.send_config_set(["interface eth4", "isis metric 5000"])

Defaults suit an OrbStack machine called "clab". Override them with the
environment variables CLAB_HOST, CLAB_PORT, CLAB_USER and CLAB_KEY.
"""
from __future__ import annotations

import argparse
import difflib
import ipaddress
import os
import re
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import paramiko
from netmiko.cisco_base_connection import CiscoSSHConnection
from netmiko.exceptions import ConfigInvalidException, NetmikoBaseException, ReadTimeout
from netmiko.no_enable import NoEnable

WORKERS = 5                    # routers handled at the same time
ERROR_PATTERN = r"(?m)^\s*%"   # vtysh starts its error messages with "%"


class LabError(Exception):
    """The lab, a router or a config change is not as expected."""


# what a connection or a command can raise when something is wrong with the lab
FAILURES = (LabError, NetmikoBaseException, paramiko.SSHException, OSError)


class Node(NamedTuple):
    lab: str
    name: str
    container: str


def vm_params() -> dict:
    """SSH settings for the VM. OrbStack listens on localhost:32222 and takes
    "<linux user>@<machine>" as the user name."""
    key = Path(os.environ.get("CLAB_KEY", "~/.orbstack/ssh/id_ed25519")).expanduser()
    if not key.exists():
        raise LabError(f"SSH key {key} not found. Is OrbStack installed on this machine? "
                       "Set CLAB_KEY to use another key.")
    return {
        "host": os.environ.get("CLAB_HOST", "localhost"),
        "port": int(os.environ.get("CLAB_PORT", "32222")),
        "username": os.environ.get("CLAB_USER", "root@clab"),
        "use_keys": True,
        "key_file": str(key),
        "allow_agent": False,
    }


def docker(params: dict) -> str:
    """docker needs sudo unless we log in to the VM as root."""
    return "docker" if params["username"].split("@")[0] == "root" else "sudo -n docker"


class FrrVtysh(NoEnable, CiscoSSHConnection):
    """Netmiko connection that ends up in vtysh inside an FRR container.

    vtysh behaves like a Cisco IOS CLI, so send_command() and send_config_set()
    work as usual.
    """

    def __init__(self, *args, container: str, docker_cmd: str = "docker", **kwargs):
        self.container = container
        self.docker_cmd = docker_cmd
        super().__init__(*args, **kwargs)

    def session_preparation(self) -> None:
        try:                               # the VM's shell prompt
            self.read_until_pattern(pattern=r"[#$%>]\s*$", read_timeout=5)
        except ReadTimeout:
            pass                           # unusual prompt; the shell is ready by now
        # TERM=dumb keeps colour and cursor codes out of the output. The quotes
        # in CLAB_"CLOSED" stop the echoed command line from matching below.
        self.write_channel(
            f"{self.docker_cmd} exec -e TERM=dumb -it {shlex.quote(self.container)} vtysh"
            '; echo CLAB_"CLOSED"' + self.RETURN)
        out = self.read_until_pattern(
            pattern=r"CLAB_CLOSED|[\r\n][\w.-]+# $", read_timeout=30)
        if "CLAB_CLOSED" in out:
            out = re.sub(r"\x1b\].*?\x1b\\", "", out)    # the shell's hidden codes
            reason = out.split("CLAB_CLOSED")[0].strip().splitlines()[-1]
            raise LabError(f"cannot open vtysh in {self.container}: {reason}")
        self.set_base_prompt()
        self.disable_paging(command="terminal length 0")

    def cleanup(self, command: str = "exit") -> None:
        """Leave vtysh before the SSH session closes, so none is left in the container."""
        self.write_channel(f"end{self.RETURN}{command}{self.RETURN}")
        try:
            self.read_until_pattern(pattern="CLAB_CLOSED", read_timeout=5)
        except ReadTimeout:
            pass


def run_on_vm(command: str, timeout: int = 30) -> str:
    """Run one command on the VM and return its output. timeout is the longest
    silence allowed, in seconds.

    This runs without an interactive shell. Netmiko would have to recognise the
    VM's prompt, and newer Ubuntu shells put hidden codes in it that change every time.
    """
    p = vm_params()
    with paramiko.SSHClient() as ssh:
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(p["host"], p["port"], p["username"], key_filename=p["key_file"],
                    allow_agent=False, look_for_keys=False, timeout=10)
        _, stdout, stderr = ssh.exec_command(command, timeout=timeout)
        out, err = stdout.read().decode(), stderr.read().decode()
        if stdout.channel.recv_exit_status() != 0:
            raise LabError(f"command failed on the VM:\n{(out + err).strip()}")
    return out


def list_nodes(lab: str | None = None, hosts: bool = False) -> list[Node]:
    """FRR routers of the running labs, found by the labels containerlab sets.
    hosts=True adds the containers that are not routers, such as h1 in evpn-vxlan."""
    fmt = '{{.Label "containerlab"}}|{{.Label "clab-node-name"}}|{{.Names}}|{{.Image}}'
    cmd = f"{docker(vm_params())} ps --filter label=containerlab --format {shlex.quote(fmt)}"
    nodes = []
    for line in run_on_vm(cmd).splitlines():
        lab_name, name, container, image = line.split("|")
        if (hosts or "frr" in image) and lab in (None, lab_name):
            nodes.append(Node(lab_name, name, container))
    # R2 before R10
    return sorted(nodes, key=lambda n: (n.lab, [int(s) if s.isdigit() else s
                                                for s in re.split(r"(\d+)", n.name)]))


def find_nodes(names: str, lab: str | None = None, hosts: bool = False) -> list[Node]:
    """Turn "N1,N4" or "all" into running routers (and hosts, with hosts=True)."""
    nodes = list_nodes(lab, hosts)
    if not nodes:
        raise LabError(f"no running FRR routers found{f' in lab {lab}' if lab else ''}. "
                       "Deploy the lab first (sudo containerlab deploy -t ...).")
    labs = sorted({n.lab for n in nodes})
    if len(labs) > 1:
        raise LabError(f"several labs are running ({', '.join(labs)}). Pick one with --lab.")
    if names == "all":
        return nodes
    by_name = {n.name.lower(): n for n in nodes}
    wanted = list(dict.fromkeys(w.strip().lower() for w in names.split(",") if w.strip()))
    missing = [w for w in wanted if w not in by_name]
    if missing or not wanted:
        raise LabError(f"no such node in {labs[0]}: {', '.join(missing) or names!r}. "
                       f"Running: {', '.join(n.name for n in nodes)}")
    return [by_name[w] for w in wanted]


def connect(node: Node | str, lab: str | None = None) -> FrrVtysh:
    """Open vtysh on a router, given its name ("N1") or a Node from find_nodes()."""
    if isinstance(node, str):
        found = find_nodes(node, lab)
        if len(found) != 1:
            raise LabError("connect() takes one router; loop over find_nodes() for more")
        node = found[0]
    params = vm_params()
    return FrrVtysh(device_type="cisco_ios", container=node.container,
                    docker_cmd=docker(params), **params)


def show(node: Node, commands: list[str]) -> str:
    out = []
    with connect(node) as r:
        for c in commands:
            out.append(f"{node.name}# {c}\n{r.send_command(c, read_timeout=60)}")
    return "\n".join(out)


def configure(node: Node, lines: list[str]) -> str:
    """Send config lines and return what changed in the running config, as a diff.

    Stops at the first line the router rejects. Lines before it stay applied.
    Nothing is written to frr.conf, so redeploying the lab undoes the change.
    """
    with connect(node) as r:
        before = r.send_command("show running-config", read_timeout=60)
        error = None
        try:
            r.send_config_set(lines, error_pattern=ERROR_PATTERN)
        except ConfigInvalidException as exc:
            error = str(exc)
            r.exit_config_mode()
        after = r.send_command("show running-config", read_timeout=60)
        diff = "\n".join(difflib.unified_diff(
            before.splitlines(), after.splitlines(),
            f"{node.name} before", f"{node.name} after", lineterm="", n=2))
        if error:
            raise LabError(f"config rejected: {error}\nApplied before the error:\n"
                           f"{diff or '(nothing)'}")
    return diff or "(no change)"


def run_in(node: Node, command: str, timeout: int = 30) -> str:
    """Run a Linux command inside a node's container, without vtysh."""
    return run_on_vm(f"{docker(vm_params())} exec {shlex.quote(node.container)} {command}", timeout)


def address_of(node: Node, interface: str | None = None) -> str:
    """IPv4 address of an interface. Without one: the loopback of a router, eth1 of a host."""
    for name in [interface] if interface else ["lo", "eth1"]:
        out = run_in(node, f"ip -4 -o addr show dev {shlex.quote(name)}")
        found = [a for a in re.findall(r"inet ([\d.]+)", out) if not a.startswith("127.")]
        if found:
            return found[0]
    raise LabError(f"{node.name} has no IPv4 address on {interface or 'lo or eth1'}")


def is_ip(text: str) -> bool:
    try:
        ipaddress.IPv4Address(text)
        return True
    except ValueError:
        return False


def resolve(node: Node, dest: Node | str, source: str | None) -> tuple[str, str | None]:
    """Addresses to test between. A Node as destination means its loopback, and then
    the default source is this node's loopback too. source can be an interface name."""
    if isinstance(dest, Node):
        source = source or address_of(node)
        dest = address_of(dest)
    if source and not is_ip(source):
        source = address_of(node, source)
    return dest, source


def ping(node: Node, dest: Node | str, source: str | None = None, count: int = 5) -> str:
    """Ping from a node. Raises LabError when nothing answers."""
    dest, source = resolve(node, dest, source)
    cmd = f"ping -c {int(count)} -W 2" + (f" -I {source}" if source else "")
    # with no replies ping stays silent until it ends
    return run_in(node, f"{cmd} {shlex.quote(dest)}", timeout=int(count) + 30).strip()


def traceroute(node: Node, dest: Node | str, source: str | None = None) -> str:
    """Trace the path from a node: one probe per hop, at most 20 hops."""
    dest, source = resolve(node, dest, source)
    cmd = "traceroute -n -q 1 -w 2 -m 20" + (f" -s {source}" if source else "")
    # 2>&1 sends traceroute's header line along with the hops
    return run_in(node, f"{cmd} {shlex.quote(dest)} 2>&1", timeout=60).strip()


def run_all(nodes: list[Node], func) -> bool:
    """Run func on every router, print the results in order, return True if all worked."""
    def one(node):
        try:
            return True, func(node)
        except FAILURES as exc:
            return False, f"ERROR: {str(exc).strip()}"

    ok = True
    with ThreadPoolExecutor(WORKERS) as pool:
        for node, (good, text) in zip(nodes, pool.map(one, nodes)):
            print(f"===== {node.name} ({node.lab}) =====\n{text}\n")
            ok = ok and good
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="Read and change FRR routers in a containerlab lab")
    sub = ap.add_subparsers(dest="action", required=True)
    p = sub.add_parser("nodes", help="list the running routers")
    p.add_argument("--lab", help="lab name, e.g. backbone20")
    for name, text in (("show", "run show commands"), ("config", "change the configuration")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--lab", help="lab name, needed when several labs are running")
        p.add_argument("-n", "--nodes", required=True, help='"N1", "N1,N4" or "all"')
        p.add_argument("lines", nargs="*", help="commands, one per argument, in quotes")
        if name == "config":
            p.add_argument("-f", "--file", type=Path, help="read the config lines from a file")
            p.add_argument("--dry-run", action="store_true", help="only print what would be sent")
    for name, text in (("ping", "ping from a node"), ("traceroute", "trace the path from a node")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--lab", help="lab name, needed when several labs are running")
        p.add_argument("-n", "--nodes", required=True, help='where to run it: "N1", "N1,N4" or "all"')
        p.add_argument("dest", help='IPv4 address, or a node name such as "N20" for its loopback')
        p.add_argument("-s", "--source", help="source address, or an interface such as dc0")
        if name == "ping":
            p.add_argument("-c", "--count", type=int, default=5, help="pings to send (default 5)")
    args = ap.parse_args()

    try:
        if args.action == "nodes":
            for n in list_nodes(args.lab):
                print(f"{n.lab:<14}{n.name:<10}{n.container}")
            return 0
        if args.action in ("ping", "traceroute"):
            if args.action == "ping" and args.count < 1:
                ap.error("--count must be at least 1")
            nodes = find_nodes(args.nodes, args.lab, hosts=True)
            dest = args.dest if is_ip(args.dest) else find_nodes(args.dest, args.lab, hosts=True)[0]
            if args.action == "ping":
                return 0 if run_all(nodes, lambda n: ping(n, dest, args.source, args.count)) else 1
            return 0 if run_all(nodes, lambda n: traceroute(n, dest, args.source)) else 1
        lines = list(args.lines)
        if args.action == "config" and args.file:
            lines += [ln.rstrip() for ln in args.file.read_text().splitlines()
                      if ln.strip() and not ln.lstrip().startswith("!")]
        if not lines:
            ap.error("give at least one command")
        if args.action == "show" and any(ln.split()[:1] == ["ping"] for ln in lines):
            ap.error("vtysh's ping never stops by itself; use: clab_netmiko.py ping -n N1 N20")
        nodes = find_nodes(args.nodes, args.lab)
        if args.action == "show":
            return 0 if run_all(nodes, lambda n: show(n, lines)) else 1
        if args.dry_run:
            print(f"Would send to {', '.join(n.name for n in nodes)}:")
            print("\n".join(f"  {ln}" for ln in lines))
            return 0
        return 0 if run_all(nodes, lambda n: configure(n, lines)) else 1
    except FAILURES as exc:
        print(f"ERROR: {str(exc).strip()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
