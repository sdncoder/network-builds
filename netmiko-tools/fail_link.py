#!/usr/bin/env python3
"""Example: fail a link in the 20-node lab, watch the route move, restore the link.

Shuts link 4, Seattle (N1 eth4) to Denver (N7 eth1), and prints Seattle's route to
Albuquerque (N16) before, during and after. Needs the backbone20 lab running.
"""
import time

from clab_netmiko import connect, find_nodes

LINK = {"N1": "eth4", "N7": "eth1"}
ROUTE = "show ip route 10.0.0.16"
CONVERGE = 15    # seconds for IS-IS to settle

nodes = {n.name: n for n in find_nodes("N1,N7", lab="backbone20")}


def set_link(command):
    for name, interface in LINK.items():
        with connect(nodes[name]) as router:
            router.send_config_set([f"interface {interface}", command], error_pattern=r"(?m)^\s*%")


with connect(nodes["N1"]) as seattle:
    route = seattle.send_command(ROUTE)
    if "isis" not in route:
        raise SystemExit(f"No IS-IS route yet, try again in a minute:\n{route}")
    print("--- link up\n" + route)
    try:
        set_link("shutdown")
        time.sleep(CONVERGE)
        print("--- link 4 down\n" + seattle.send_command(ROUTE))
    finally:
        set_link("no shutdown")
    time.sleep(CONVERGE)
    print("--- link 4 restored\n" + seattle.send_command(ROUTE))
