#!/usr/bin/env python3
"""Break the primary web server (web4, Chicago) and time how fast DNS moves clients to web16.

    ./glb_failover.py               stop the web server: the network stays up, only DNS notices
    ./glb_failover.py --fail link   shut N4's port to web4 with Netmiko

Needs the backbone20 lab running. Takes about a minute and always repairs what it broke.
"""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from clab_netmiko import (ERROR_PATTERN, FAILURES, LabError, connect, docker, find_nodes, run_in,
                          run_on_vm, vm_params)

CLIENTS = "client2,client18"
PRIMARY, BACKUP = "web4", "web16"
ROUTER, PORT = "N4", "eth5"                 # where web4 is connected
READY = 8                                   # seconds to check that the clients use web4
BEFORE, DOWN, AFTER = 6, 20, 18             # seconds to watch each phase


def vm_time():
    """The clients' timestamps come from the VM's clock, so take ours there too."""
    return float(run_on_vm("date +%s.%N"))


def watch(client, seconds):
    """Rows of (time, [answer per DNS server], web reply) from glb_watch on a client."""
    out = run_on_vm(f"{docker(vm_params())} exec {client.container} glb_watch {seconds}")
    head, *lines = out.splitlines()
    servers = [w[1:] for w in head.split() if w.startswith("@")]
    rows = []
    for line in lines:
        words = line.split()
        n = 1 + len(servers)
        rows.append((float(words[0]), words[1:n], " ".join(words[n:])))
    return servers, rows


def moved(rows, start, end, good):
    """Seconds from start until every row up to end is good."""
    part = [r for r in rows if start <= r[0] < end]
    bad = [i for i, r in enumerate(part) if not good(r)]
    if not part or (bad and bad[-1] == len(part) - 1):
        return "never"
    return f"{part[bad[-1] + 1][0] - start:.1f} s" if bad else "under 1 s"


def main():
    ap = argparse.ArgumentParser(description="Time a DNS (GLB) failover from web4 to web16")
    ap.add_argument("--fail", choices=("web", "link"), default="web",
                    help="web: stop the web server. link: shut N4's port to it")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every client row")
    args = ap.parse_args()
    how, verbose = args.fail, args.verbose

    names = f"{CLIENTS},{PRIMARY},{BACKUP},{ROUTER}"
    nodes = {n.name: n for n in find_nodes(names, lab="backbone20", hosts=True)}
    clients = [nodes[c] for c in CLIENTS.split(",")]
    web = nodes[PRIMARY]
    ip = {w: run_in(nodes[w], "ip -4 -o addr show dev eth1").split("inet ")[1].split("/")[0]
          for w in (PRIMARY, BACKUP)}

    # The first query after a while starts the health checks, and its answer can be either
    # server. Watch for longer than the TTL so the clients are past that.
    with ThreadPoolExecutor(len(clients)) as pool:
        ready = list(pool.map(lambda c: watch(c, READY), clients))
    for c, (_, rows) in zip(clients, ready):
        if rows[-1][1] != [ip[PRIMARY]] * len(rows[-1][1]) or not rows[-1][2].startswith(PRIMARY):
            raise LabError(f"{c.name} is not on {PRIMARY} to begin with: {rows[-1]}")

    # Log in and open the port's config now, because that takes seconds and would
    # otherwise count as failover time.
    router = connect(nodes[ROUTER]) if how == "link" else None

    def port(command, first=False):
        router.send_config_set([command], enter_config_mode=first, exit_config_mode=False,
                               error_pattern=ERROR_PATTERN)

    if router:
        port(f"interface {PORT}", first=True)

    def fail():
        port("shutdown") if router else run_in(web, "pkill httpd")

    def repair():
        if router:
            port("no shutdown")
            router.disconnect()
        else:
            run_in(web, "sh -c 'pidof httpd || httpd -p 80 -h /www'")

    print(f"Breaking {PRIMARY} ({how}) for {DOWN} s ...", flush=True)
    with ThreadPoolExecutor(len(clients)) as pool:
        jobs = [pool.submit(watch, c, BEFORE + DOWN + AFTER) for c in clients]
        time.sleep(BEFORE)
        try:
            t_fail = vm_time()
            fail()
            time.sleep(DOWN)
        finally:
            t_repair = vm_time()
            repair()
        results = [j.result() for j in jobs]

    for c, (servers, rows) in zip(clients, results):
        print(f"\n===== {c.name} =====")
        if verbose:
            for t, answers, reply in rows:
                print(f"{t - t_fail:7.1f}  {'  '.join(answers)}  {reply}")
        end = rows[-1][0] + 1
        print(f"{'':<34}{'to ' + BACKUP:<12}back to {PRIMARY}")
        for i, s in enumerate(servers):
            print(f"{'DNS answer from ' + s:<34}"
                  f"{moved(rows, t_fail, t_repair, lambda r: r[1][i] == ip[BACKUP]):<12}"
                  f"{moved(rows, t_repair, end, lambda r: r[1][i] == ip[PRIMARY])}")
        print(f"{'User, reusing DNS until TTL':<34}"
              f"{moved(rows, t_fail, t_repair, lambda r: r[2].startswith(BACKUP + ' ')):<12}"
              f"{moved(rows, t_repair, end, lambda r: r[2].startswith(PRIMARY + ' '))}")
        failed = sum(r[2].startswith("FAILED") for r in rows)
        print(f"Failed web requests: {failed} of {len(rows)}")


if __name__ == "__main__":
    try:
        main()
    except FAILURES as exc:
        sys.exit(f"ERROR: {str(exc).strip()}")
