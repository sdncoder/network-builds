#!/usr/bin/env python3
"""lab_exporter: IS-IS metrics for the FRR lab, which frr_exporter does not have.

One container serves every router. It runs in the VM's process namespace, finds each
router's isisd process, and asks it over FRR's own socket (what vtysh does). It also
exports lab.json, which says what each interface and BGP peer is, so that dashboards can
say "N1 > N7" and not "eth4". It only sends show commands.

Metrics on :9343/metrics. A neighbor that should be there and is not has the value 0.
"""
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LAB = json.load(open(os.environ.get("LAB_FILE", "/lab.json")))
PROC, PORT = os.environ.get("PROC", "/proc"), 9343


def routers():
    """hostname -> path of the root filesystem, for each container that runs isisd"""
    out = {}
    for pid in filter(str.isdigit, os.listdir(PROC)):
        try:
            if open(f"{PROC}/{pid}/comm").read().strip() == "isisd":
                root = f"{PROC}/{pid}/root"
                out[open(f"{root}/etc/hostname").read().strip()] = root
        except OSError:      # the process ended, or it is not ours to read
            continue
    return out


def ask(root, command):
    """One show command. isisd ends its answer with three zero bytes and a status byte."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect(f"{root}/run/frr/isisd.vty")
        s.sendall(command.encode() + b"\0")
        data = b""
        while data[-4:-1] != b"\0\0\0":
            chunk = s.recv(65536)
            if not chunk:
                raise OSError("isisd closed the connection")
            data += chunk
    return json.loads(data[:-4])


def isis(root):
    """({(interface, neighbor) that are Up}, LSPs in the database, SPF runs), or None if
    isisd is gone or frozen"""
    try:
        return read_isis(root)
    except (OSError, ValueError):
        return None


def read_isis(root):
    up = {(c["interface"], c["adj"]) for a in ask(root, "show isis neighbor json")["areas"]
          for c in a["circuits"] if c.get("state") == "Up"}
    lsps = sum(len(lv.get("lsps", [])) for a in ask(root, "show isis database json")["areas"]
               for lv in a["levels"])
    spf = sum(lv.get("last-run-count", 0) for a in ask(root, "show isis summary json")["areas"]
              for lv in a["levels"])
    return up, lsps, spf


def collect():
    out = {}

    def add(name, mtype, text, value, /, **labels):
        lines = out.setdefault(name, [f"# HELP {name} {text}", f"# TYPE {name} {mtype}"])
        lines.append(name + "{" + ",".join(f'{k}="{v}"' for k, v in labels.items()) + f"}} {value}")

    roots = routers()
    # all at once, so frozen routers cannot make the scrape time out
    with ThreadPoolExecutor(len(LAB["nodes"])) as pool:
        answers = pool.map(lambda n: isis(roots.get(n, "/none")), LAB["nodes"])
    for node, answer in zip(LAB["nodes"], answers):
        up, lsps, spf = answer or (set(), 0, 0)
        add("isis_up", "gauge", "1 if isisd answered", int(answer is not None), node=node)
        if answer:
            add("isis_lsps", "gauge", "LSPs in the link-state database", lsps, node=node)
            add("isis_spf_runs_total", "counter", "SPF runs since isisd started", spf, node=node)
        for i in LAB["interfaces"]:
            if i["node"] == node and i["kind"] == "backbone":
                add("isis_neighbor_up", "gauge", "1 if the expected IS-IS neighbor is Up",
                    int((i["device"], i["peer"]) in up), **i)
    for i in LAB["interfaces"]:
        add("lab_interface_info", "gauge", "What each router interface connects to", 1, **i)
    for ip, name in LAB["bgp_peers"].items():
        add("lab_bgp_peer_info", "gauge", "Router name behind each BGP peer address", 1,
            peer=ip, peer_name=name)
    return "\n".join(line for lines in out.values() for line in lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = collect().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
