#!/usr/bin/env python3
"""Generate the 20-node, 4-DC FRR containerlab lab: topology file, FRR configs,
address plan, drawing and monitoring (see build_monitoring.py).

The nodes, metros and 34 links come from the NetworkX model in
sdncoder/network-graphs, 20node-4dc-model/backbone_20node_model.py
(report.txt there lists the same links and km). Data centers sit at
N1 Seattle, N4 Chicago, N16 Albuquerque and N20 Miami. DNS servers, web servers
and clients for DNS steering (GLB) hang off six of the routers, see HOSTS.
Two external ISP routers, one per coast, connect by eBGP, see ISPS.

Run:  python3 build_lab.py      (needs networkx and matplotlib; pyshp for state outlines)
"""
import ipaddress
import math
import os
import urllib.request
import zipfile
from pathlib import Path

import build_monitoring

HERE = Path(__file__).resolve().parent
LAB = "backbone20"
IMAGE = "quay.io/frrouting/frr:10.2.1"
ASN = 65000
RRS = ("N7", "N17")           # BGP route reflectors: Denver (west), Washington DC (east)
DCS = ("N1", "N4", "N16", "N20")
# Data center networks: each DC router gets a dummy interface dc0 with
# 172.16.<n>.1/24, announced in iBGP with two standard communities: 65000:1000
# (any data center) and 65000:1<nnn> (this data center, e.g. 65000:1016 for N16).
# Non-DC routers keep a 172.16.<n>.0/24 blackhole as a stand-in prefix.
DC_IF = "dc0"
DC_ALL_COMM = f"{ASN}:1000"
# Extra dummy interfaces: node -> [(name, address)]. The network is announced in
# iBGP like dc0's, with the same communities when the node is a data center.
EXTRA_IFS = {"N4": [("loop44", "172.16.44.1/24")],
             "N16": [("loop44", "172.16.44.1/24")]}
# Data center DR: these networks are the backup copy on that node. The node tags
# them with BACKUP_COMM, and the route reflectors give tagged routes BACKUP_PREF
# (the default is 100), so the other data center wins while it announces the network.
DR_BACKUP = {"N16": ["172.16.44.0/24"]}
BACKUP_COMM = f"{ASN}:90"
BACKUP_PREF = 90

# Linux hosts for DNS steering (GLB): name -> (router, role). Each sits on its own
# port of that router, on 172.16.<100+n>.0/24: router .1, host .10.
HOST_IMAGE = "nicolaka/netshoot:v0.13"
PDNS_IMAGE = "powerdns/pdns-auth-50:5.0.11"
HOSTS = {
    "web4": ("N4", "web"), "web16": ("N16", "web"),
    "dns7": ("N7", "dns"), "dns17": ("N17", "dns"),
    "client2": ("N2", "client"), "client18": ("N18", "client"),
}
GLB_ZONE = "app.lab"
GLB_TTL = 5                       # seconds a client may keep an answer
GLB_CHECK = 2                     # seconds between health checks
GLB_PRIMARY, GLB_BACKUP = "web4", "web16"
GLB_WEIGHTS = (80, 20)            # weighted.app.lab: primary, backup
GLB_WEST = ["client2"]            # region.app.lab: these clients get the backup (west) site

# Internet edge: two external ISP routers, one per coast. Each connects by eBGP to two
# backbone routers and to the other ISP, and has one user network behind it.
ISPS = {   # name: ASN, user network (router .1, user .10), user host
    "isp1": {"asn": 64501, "coast": "west", "net": "192.0.2", "user": "user1"},
    "isp2": {"asn": 64502, "coast": "east", "net": "203.0.113", "user": "user2"},
}
EDGES = [("N2", "isp1", 10), ("N3", "isp1", 100),      # (router, ISP, MED it sends).
         ("N18", "isp2", 10), ("N19", "isp2", 100)]    # The ISP prefers the lower MED
# Anycast: the same address in two PoPs. Each PoP's router has a static route to its
# server and announces the prefix while that route is there. pop_health.sh removes the
# route when the server stops answering.
ANYCAST_NET, ANYCAST_IP = "198.51.100.0/24", "198.51.100.1"
POPS = {"pop2": "N2", "pop18": "N18"}                  # server: router
POP_ALL_COMM = f"{ASN}:2000"      # any PoP; 65000:2<nnn> is that PoP, e.g. 65000:2018
ISP_USE_LAST = 80                 # community <ISP ASN>:80 asks the ISP to use the path last
EBGP_BFD = (3, 300)               # missed packets, ms between packets: down in about 1 s
IBGP_BFD = (5, 1000)              # slower, so IS-IS can reroute first


def pop_net(h):
    return f"172.16.{120 + int(POPS[h][1:])}"


def pop_comm(n):
    return f"{ASN}:{2000 + int(n[1:])}"


def edge_pop(n):
    """The PoP router on the same ISP as edge router n."""
    isp = next(i for e, i, _ in EDGES if e == n)
    return next(e for e, i, _ in EDGES if i == isp and e in POPS.values())


def learned_comm(isp):
    return f"{ASN}:{3000 + list(ISPS).index(isp) + 1}"


def host_net(h):
    return f"172.16.{100 + int(HOSTS[h][0][1:])}"


def host_ip(h):
    return f"{host_net(h)}.10"


def hosts_by_role(role):
    return [h for h, (_, r) in HOSTS.items() if r == role]


def dc_comm(n):
    return f"{ASN}:{1000 + int(n[1:])}"

# node: (metro, lat, lon)
SITES = {
    "N1": ("Seattle", 47.61, -122.33), "N2": ("San Francisco", 37.77, -122.42),
    "N3": ("Los Angeles", 34.05, -118.24), "N4": ("Chicago", 41.88, -87.63),
    "N5": ("Phoenix", 33.45, -112.07), "N6": ("Salt Lake City", 40.76, -111.89),
    "N7": ("Denver", 39.74, -104.99), "N8": ("Dallas", 32.78, -96.80),
    "N9": ("Houston", 29.76, -95.37), "N10": ("Kansas City", 39.10, -94.58),
    "N11": ("Minneapolis", 44.98, -93.27), "N12": ("St. Louis", 38.63, -90.20),
    "N13": ("Nashville", 36.16, -86.78), "N14": ("Atlanta", 33.75, -84.39),
    "N15": ("Cleveland", 41.50, -81.69), "N16": ("Albuquerque", 35.08, -106.65),
    "N17": ("Washington DC", 38.91, -77.04), "N18": ("New York", 40.71, -74.01),
    "N19": ("Boston", 42.36, -71.06), "N20": ("Miami", 25.76, -80.19),
}
NODES = [f"N{i}" for i in range(1, 21)]

# (a, b, route km), all 100G. The IS-IS metric of each link is its route km,
# so the IGP picks the same shortest-km paths as the model.
LINKS = [
    ("N1", "N2", 1422), ("N1", "N3", 2010), ("N1", "N6", 1464), ("N1", "N7", 2133),
    ("N2", "N3", 727), ("N2", "N6", 1254), ("N3", "N5", 747),
    ("N4", "N11", 742), ("N4", "N12", 549), ("N4", "N13", 832), ("N4", "N15", 643),
    ("N5", "N8", 1850), ("N5", "N16", 689), ("N6", "N7", 775),
    ("N7", "N10", 1165), ("N7", "N16", 700),
    ("N8", "N9", 471), ("N8", "N12", 1146), ("N8", "N16", 1227),
    ("N9", "N10", 1353), ("N9", "N20", 2024),
    ("N10", "N11", 861), ("N10", "N16", 1507), ("N11", "N19", 2345),
    ("N12", "N13", 531), ("N13", "N14", 449),
    ("N14", "N17", 1135), ("N14", "N20", 1269),
    ("N15", "N17", 635), ("N15", "N19", 1149),
    ("N17", "N18", 425), ("N17", "N20", 1939),
    ("N18", "N19", 398), ("N18", "N20", 2285),
]


def num(n):
    return int(n[1:])


def check():
    """Re-check the model's rules on the link list before writing anything."""
    import networkx as nx
    g = nx.Graph()
    g.add_weighted_edges_from(LINKS, weight="km")
    assert sorted(g, key=num) == NODES and len(LINKS) == 34
    for d in DCS:
        assert g.degree(d) == 4, d
    for n in NODES:
        assert g.degree(n) >= 3, n
    out = []
    for i, a in enumerate(DCS):
        for b in DCS[i + 1:]:
            h = g.subgraph([n for n in g if n not in DCS or n in (a, b)])
            k = len(list(nx.node_disjoint_paths(h, a, b)))
            assert k >= 2, (a, b)
            p = nx.shortest_path(g, a, b, weight="km")
            km = nx.path_weight(g, p, "km")
            out.append((a, b, k, p, km))
    return out


def build():
    ifaces = {n: [] for n in NODES}   # (ifname, ip/31, peer, peer_if, link_no, km)
    link_rows = []
    for k, (a, b, km) in enumerate(LINKS, start=1):
        ia, ib = f"eth{len(ifaces[a]) + 1}", f"eth{len(ifaces[b]) + 1}"
        net = f"10.1.{k}"
        ifaces[a].append((ia, f"{net}.0/31", b, ib, k, km))
        ifaces[b].append((ib, f"{net}.1/31", a, ia, k, km))
        link_rows.append((k, a, ia, f"{net}.0", b, ib, f"{net}.1", km))

    host_if = {}   # host -> its router's port, the first one after the backbone links
    for h, (n, _) in HOSTS.items():
        assert n not in [HOSTS[o][0] for o in host_if], f"one host per router: {n}"
        host_if[h] = f"eth{len(ifaces[n]) + 1}"

    # ISP edge links E1.. (100.64.<k>.0/31), then the PoP servers and users
    edges, isp_if = {}, {i: [] for i in ISPS}     # edges: router -> its eBGP link
    next_if = {n: len(ifaces[n]) + 1 + sum(r == n for r, _ in HOSTS.values()) for n in NODES}
    pop_if = {}
    for h, n in POPS.items():
        pop_if[h] = f"eth{next_if[n]}"
        next_if[n] += 1
    for k, (n, isp, med) in enumerate(EDGES, start=1):
        ie = f"eth{len(isp_if[isp]) + 1}"
        edges[n] = {"k": k, "isp": isp, "med": med, "if": f"eth{next_if[n]}", "ip": f"100.64.{k}.0",
                    "isp_if": ie, "isp_ip": f"100.64.{k}.1"}
        isp_if[isp].append((ie, f"100.64.{k}.1", n))
    (i1, i2), kp = ISPS, len(EDGES) + 1
    isp_if[i1].append((f"eth{len(isp_if[i1]) + 1}", f"100.64.{kp}.0", i2))
    isp_if[i2].append((f"eth{len(isp_if[i2]) + 1}", f"100.64.{kp}.1", i1))
    user_if = {i: f"eth{len(isp_if[i]) + 1}" for i in ISPS}

    # containerlab topology
    t = [f"name: {LAB}", "", "topology:", "  kinds:", "    linux:",
         f"      image: {IMAGE}", "", "  nodes:"]
    for n in NODES:
        role = "data center" if n in DCS else ("transit, BGP RR" if n in RRS else "transit")
        t += [f"    {n}:   # {SITES[n][0]}, {role}", "      kind: linux", "      binds:",
              "        - configs/daemons:/etc/frr/daemons",
              "        - configs/vtysh.conf:/etc/frr/vtysh.conf",
              f"        - configs/{n}/frr.conf:/etc/frr/frr.conf"]
        if n in POPS.values():
            t.append("        - pop_health.sh:/usr/local/bin/pop_health:ro")
        # dummy interfaces (the DC network and any extras); zebra adds the
        # address from frr.conf as soon as the interface appears
        dummies = ([DC_IF] if n in DCS else []) + [ifn for ifn, _ in EXTRA_IFS.get(n, [])]
        if dummies or n in POPS.values():
            t.append("      exec:")
        for h in [h for h, r in POPS.items() if r == n]:
            t.append(f'        - sh -c "nohup pop_health {pop_net(h)}.10 {ANYCAST_NET} '
                     f'>/tmp/pop_health.log 2>&1 &"')
        for ifn in dummies:
            t += [f"        - ip link add {ifn} type dummy",
                  f"        - ip link set {ifn} up"]
    for h, (n, role) in HOSTS.items():
        t += [f"    {h}:   # {ROLE_TEXT[role]} at {n} {SITES[n][0]}", "      kind: linux",
              f"      image: {HOST_IMAGE}"]
        if role == "web":
            t += ["      binds:", f"        - configs/{h}/www:/www:ro"]
        elif role == "client":
            t += ["      binds:", "        - configs/client/resolv.conf:/etc/resolv.conf:ro",
                  "        - glb_watch.sh:/usr/local/bin/glb_watch:ro"]
        t += ["      exec:", f"        - ip addr add {host_ip(h)}/24 dev eth1",
              f"        - ip route add 172.16.0.0/16 via {host_net(h)}.1",
              f"        - ip route add 10.0.0.0/8 via {host_net(h)}.1",
              f"        - ip route add {ANYCAST_NET} via {host_net(h)}.1"]
        if role == "web":
            t.append("        - httpd -p 80 -h /www")
        if role == "dns":
            # the PowerDNS image has no ip command, so the server runs in a second
            # container that shares this host's network
            t += [f"    p{h}:   # PowerDNS, on {h}'s address", "      kind: linux",
                  f"      image: {PDNS_IMAGE}", f"      network-mode: container:{h}",
                  "      startup-delay: 5   # lets the host's network come up first",
                  "      binds:",
                  "        - configs/dns/pdns.conf:/etc/powerdns/pdns.conf:ro",
                  "        - configs/dns/named.conf:/etc/powerdns/named.conf:ro",
                  f"        - configs/dns/{GLB_ZONE}.zone:/etc/powerdns/{GLB_ZONE}.zone:ro"]
    for isp, d in ISPS.items():
        t += [f"    {isp}:   # external ISP, {d['coast']} coast, AS {d['asn']}", "      kind: linux",
              "      binds:", "        - configs/daemons:/etc/frr/daemons",
              "        - configs/vtysh.conf:/etc/frr/vtysh.conf",
              f"        - configs/{isp}/frr.conf:/etc/frr/frr.conf"]
    for h, n in POPS.items():
        gw = f"{pop_net(h)}.1"
        t += [f"    {h}:   # anycast server at {n} {SITES[n][0]}", "      kind: linux",
              f"      image: {HOST_IMAGE}", "      binds:", f"        - configs/{h}/www:/www:ro",
              "      exec:", f"        - ip addr add {pop_net(h)}.10/24 dev eth1",
              f"        - ip addr add {ANYCAST_IP}/32 dev lo"]
        t += [f"        - ip route add {net} via {gw}" for net in
              ["172.16.0.0/16", "10.0.0.0/8"] + [f"{d['net']}.0/24" for d in ISPS.values()]]
        t.append("        - httpd -p 80 -h /www")
    for isp, d in ISPS.items():
        t += [f"    {d['user']}:   # internet user behind {isp}", "      kind: linux",
              f"      image: {HOST_IMAGE}", "      binds:",
              "        - configs/users/names:/etc/lab_names:ro",
              "        - anycast_watch.sh:/usr/local/bin/anycast_watch:ro",
              "      exec:", f"        - ip addr add {d['net']}.10/24 dev eth1"]
        t += [f"        - ip route add {net} via {d['net']}.1" for net in
              [ANYCAST_NET] + [f"{o['net']}.0/24" for o in ISPS.values() if o is not d]]
    t += ["", "  links:"]
    for k, a, ia, _, b, ib, _, km in link_rows:
        t.append(f'    - endpoints: ["{a}:{ia}", "{b}:{ib}"]   # link {k}, '
                 f'{SITES[a][0]} - {SITES[b][0]}, {km} km')
    for h, (n, role) in HOSTS.items():
        t.append(f'    - endpoints: ["{n}:{host_if[h]}", "{h}:eth1"]   # {ROLE_TEXT[role]}, '
                 f'{host_net(h)}.0/24')
    for h, n in POPS.items():
        t.append(f'    - endpoints: ["{n}:{pop_if[h]}", "{h}:eth1"]   # anycast server, '
                 f'{pop_net(h)}.0/24')
    for n, e in edges.items():
        t.append(f'    - endpoints: ["{n}:{e["if"]}", "{e["isp"]}:{e["isp_if"]}"]   # E{e["k"]}, eBGP, '
                 f'100.64.{e["k"]}.0/31')
    t.append(f'    - endpoints: ["{i1}:{isp_if[i1][-1][0]}", "{i2}:{isp_if[i2][-1][0]}"]   # E{kp}, '
             f'ISP to ISP peering, 100.64.{kp}.0/31')
    for isp, d in ISPS.items():
        t.append(f'    - endpoints: ["{isp}:{user_if[isp]}", "{d["user"]}:eth1"]   # user, {d["net"]}.0/24')
    (HERE / f"{LAB}.clab.yml").write_text("\n".join(t) + "\n")

    # FRR configs
    cfg = HERE / "configs"
    cfg.mkdir(exist_ok=True)
    (cfg / "daemons").write_text(DAEMONS)
    (cfg / "vtysh.conf").write_text("service integrated-vtysh-config\n")
    for n in NODES:
        i = num(n)
        lo = f"10.0.0.{i}"
        c = ["frr version 10.2.1", "frr defaults traditional", f"hostname {n}",
             "log syslog informational", "service integrated-vtysh-config",
             "ip forwarding", "!"]
        if n not in DCS:
            c += [f"ip route 172.16.{i}.0/24 blackhole", "!"]
        for h in [h for h, r in POPS.items() if r == n]:
            c += [f"ip route {ANYCAST_NET} {pop_net(h)}.10", "!"]
        c += bfd_profiles(ebgp=n in edges, ibgp=True)
        c += [
             # router isis comes before the interfaces: an interface metric over 63
             # is only accepted once metric-style wide is set
             "router isis CORE", f" net 49.0001.0000.0000.{i:04d}.00",
             " is-type level-2-only", " metric-style wide",
             " log-adjacency-changes", "exit", "!",
             "interface lo", f" description {SITES[n][0]}"
             + (" data center" if n in DCS else ""),
             f" ip address {lo}/32", " ip router isis CORE", " isis passive", "exit", "!"]
        for ifn, ip, peer, pif, k, km in ifaces[n]:
            c += [f"interface {ifn}",
                  f" description to {peer} {SITES[peer][0]} {pif} (link {k}, {km} km, 100G)",
                  f" ip address {ip}", " ip router isis CORE",
                  " isis network point-to-point", " isis circuit-type level-2-only",
                  f" isis metric {km}", "exit", "!"]
        if n in DCS:
            c += [f"interface {DC_IF}",
                  f" description {SITES[n][0]} data center network (dummy, created by containerlab exec)",
                  f" ip address 172.16.{i}.1/24", "exit", "!"]
        for ifn, ip in EXTRA_IFS.get(n, []):
            c += [f"interface {ifn}",
                  " description extra loopback, announced in BGP (dummy, created by containerlab exec)",
                  f" ip address {ip}", "exit", "!"]
        for h in [h for h, (r, _) in HOSTS.items() if r == n]:
            c += [f"interface {host_if[h]}", f" description to {h} ({ROLE_TEXT[HOSTS[h][1]]})",
                  f" ip address {host_net(h)}.1/24", "exit", "!"]
        for h in [h for h, r in POPS.items() if r == n]:
            c += [f"interface {pop_if[h]}", f" description to {h} (anycast server)",
                  f" ip address {pop_net(h)}.1/24", "exit", "!"]
        e = edges.get(n)
        if e:
            d = ISPS[e["isp"]]
            c += [f"interface {e['if']}",
                  f" description to {e['isp']} AS {d['asn']} (E{e['k']}, eBGP, not in IS-IS)",
                  f" ip address {e['ip']}/31", "exit", "!"]
        c += [f"router bgp {ASN}", f" bgp router-id {lo}",
              " no bgp default ipv4-unicast", " bgp log-neighbor-changes"]
        if n in RRS:
            c.append(f" bgp cluster-id 10.0.0.255")
        c += [" neighbor IBGP peer-group", f" neighbor IBGP remote-as {ASN}",
              " neighbor IBGP update-source lo",
              " neighbor IBGP bfd", " neighbor IBGP bfd profile IBGP"]
        peers = [p for p in NODES if p != n] if n in RRS else list(RRS)
        for p in peers:
            c.append(f" neighbor 10.0.0.{num(p)} peer-group IBGP")
        if e:
            c += [f" neighbor {e['isp_ip']} remote-as {d['asn']}",
                  f" neighbor {e['isp_ip']} description {e['isp']}",
                  f" neighbor {e['isp_ip']} bfd", f" neighbor {e['isp_ip']} bfd profile EBGP"]
        nets = [f"172.16.{i}.0/24"] + [str(ipaddress.ip_interface(ip).network)
                                       for _, ip in EXTRA_IFS.get(n, [])]
        nets += [f"{host_net(h)}.0/24" for h, (r, _) in HOSTS.items() if r == n]
        c += [" !", " address-family ipv4 unicast"]
        for net in nets:
            rmap = "DC-BACKUP" if net in DR_BACKUP.get(n, []) else "DC-NETWORK"
            c.append(f"  network {net}" + (f" route-map {rmap}" if n in DCS else ""))
        if n in POPS.values():
            c.append(f"  network {ANYCAST_NET} route-map POP-ANYCAST")
        c.append("  neighbor IBGP activate")
        if e:
            c += ["  neighbor IBGP next-hop-self",
                  f"  neighbor {e['isp_ip']} activate",
                  f"  neighbor {e['isp_ip']} route-map ISP-IN in",
                  f"  neighbor {e['isp_ip']} route-map ISP-OUT out",
                  f"  neighbor {e['isp_ip']} maximum-prefix 10"]
        if n in RRS:
            c += ["  neighbor IBGP route-reflector-client",
                  "  neighbor IBGP route-map RR-IN in"]
        c += [" exit-address-family", "exit", "!"]
        if n in DCS:
            # community lists for every DC, so any DC can match the others' routes
            for d in DCS:
                c.append(f"bgp community-list standard DC-{d} seq 5 permit {dc_comm(d)}")
            c += [f"bgp community-list standard DC-ALL seq 5 permit {DC_ALL_COMM}", "!",
                  "route-map DC-NETWORK permit 10",
                  f" description tag {SITES[n][0]} DC network",
                  f" set community {DC_ALL_COMM} {dc_comm(n)}", "exit", "!"]
        if n in DR_BACKUP:
            c += ["route-map DC-BACKUP permit 10",
                  f" description tag {SITES[n][0]} as the backup data center",
                  f" set community {DC_ALL_COMM} {dc_comm(n)} {BACKUP_COMM}", "exit", "!"]
        if n in RRS:
            c += [f"bgp community-list standard BACKUP seq 5 permit {BACKUP_COMM}", "!",
                  "route-map RR-IN permit 10",
                  " description backup data center routes lose to the primary",
                  " match community BACKUP",
                  f" set local-preference {BACKUP_PREF}", "exit", "!",
                  "route-map RR-IN permit 100",
                  " description everything else unchanged", "exit", "!"]
        if n in POPS.values():
            c += ["route-map POP-ANYCAST permit 10", f" description tag the {SITES[n][0]} PoP",
                  f" set community {POP_ALL_COMM} {pop_comm(n)}", "exit", "!"]
        if e:
            c += edge_policy(n, e)
        c.append("end")
        (cfg / n).mkdir(exist_ok=True)
        (cfg / n / "frr.conf").write_text("\n".join(c) + "\n")

    build_glb(cfg)
    build_isps(cfg, isp_if, user_if)

    # address -> name, so anycast_watch can print the path a user takes
    names = [(ip, x) for _, a, _, ipa, b, _, ipb, _ in link_rows for ip, x in ((ipa, a), (ipb, b))]
    names += [(e["ip"], n) for n, e in edges.items()]
    names += [(ip, i) for i, ports in isp_if.items() for _, ip, _ in ports]
    names += [(f"{d['net']}.1", i) for i, d in ISPS.items()]
    (cfg / "users").mkdir(exist_ok=True)
    (cfg / "users" / "names").write_text("".join(f"{ip} {x}\n" for ip, x in names))

    rows = ["| Link | A side | A address | B side | B address | Route km (IS-IS metric) |",
            "|------|--------|-----------|--------|-----------|------|"]
    for k, a, ia, ipa, b, ib, ipb, km in link_rows:
        rows.append(f"| {k} | {a} {SITES[a][0]} {ia} | {ipa}/31 | "
                    f"{b} {SITES[b][0]} {ib} | {ipb}/31 | {km:,} |")
    rows += ["", "| Host | Role | Address | Router port | Router address |",
             "|------|------|---------|-------------|------|"]
    for h, (n, role) in HOSTS.items():
        rows.append(f"| {h} | {ROLE_TEXT[role]} | {host_ip(h)}/24 | {n} {SITES[n][0]} "
                    f"{host_if[h]} | {host_net(h)}.1/24 |")
    rows += ["", "| Link | A side | A address | B side | B address | Use |",
             "|------|--------|-----------|--------|-----------|-----|"]
    for n, e in edges.items():
        rows.append(f"| E{e['k']} | {n} {SITES[n][0]} {e['if']} | {e['ip']}/31 | {e['isp']} {e['isp_if']} "
                    f"| {e['isp_ip']}/31 | eBGP, AS {ASN} to AS {ISPS[e['isp']]['asn']} |")
    rows.append(f"| E{kp} | {i1} {isp_if[i1][-1][0]} | {isp_if[i1][-1][1]}/31 | {i2} {isp_if[i2][-1][0]} "
                f"| {isp_if[i2][-1][1]}/31 | ISP peering, AS {ISPS[i1]['asn']} to AS {ISPS[i2]['asn']} |")
    rows += ["", "| Host | Role | Address | Router port | Router address |",
             "|------|------|---------|-------------|------|"]
    for h, n in POPS.items():
        rows.append(f"| {h} | anycast server | {pop_net(h)}.10/24 and {ANYCAST_IP}/32 | "
                    f"{n} {SITES[n][0]} {pop_if[h]} | {pop_net(h)}.1/24 |")
    for isp, d in ISPS.items():
        rows.append(f"| {d['user']} | internet user | {d['net']}.10/24 | {isp} {user_if[isp]} | "
                    f"{d['net']}.1/24 |")
    (HERE / "address_plan.md").write_text("\n".join(rows) + "\n")

    # monitoring: what every router port and BGP peer is, so the dashboards can use names
    ports = []
    for k, a, ia, _, b, ib, _, _ in link_rows:
        ports += [(a, ia, "backbone", str(k), b, "ab"), (b, ib, "backbone", str(k), a, "ba")]
    ports += [(e, host_if[h], "host", "", h, "") for h, (e, _) in HOSTS.items()]
    ports += [(n, pop_if[h], "host", "", h, "") for h, n in POPS.items()]
    ports += [(n, e["if"], "isp", f"E{e['k']}", e["isp"], "") for n, e in edges.items()]
    peers = {f"10.0.0.{num(n)}": n for n in NODES} | {e["isp_ip"]: e["isp"] for e in edges.values()}
    build_monitoring.build(
        LAB, NODES, SITES,
        {n: "data center" if n in DCS else "route reflector" if n in RRS else "transit" for n in NODES},
        [dict(node=n, device=i, kind=kind, link=link, peer=p, name=f"{n} > {p}", dir=d)
         for n, i, kind, link, p, d in ports],
        peers, sum(len(NODES) - 1 if n in RRS else len(RRS) for n in NODES) + len(edges))
    return ifaces


def bfd_profiles(ebgp, ibgp):
    c = ["bfd"]
    for name, on, (mult, ms) in (("EBGP", ebgp, EBGP_BFD), ("IBGP", ibgp, IBGP_BFD)):
        if on:
            c += [f" profile {name}", f"  detect-multiplier {mult}", f"  transmit-interval {ms}",
                  f"  receive-interval {ms}", " exit", " !"]
    return c + ["exit", "!"]


def edge_policy(n, e):
    """Routing policy between a backbone edge router and its ISP."""
    isp, pop, asn = e["isp"], edge_pop(n), ISPS[e["isp"]]["asn"]
    c = [f"ip prefix-list ANYCAST seq 5 permit {ANYCAST_NET}"]
    c += [f"ip prefix-list INTERNET seq {5 * k} permit {d['net']}.0/24"
          for k, d in enumerate(ISPS.values(), 1)]
    # steer.sh adds "seq 5 permit <prefix>" here to pull a destination to this exit
    c += ["ip prefix-list STEER-HERE seq 100 deny any",
          f"bgp community-list standard LOCAL-POP seq 5 permit {pop_comm(pop)}", "!",
          "route-map ISP-IN permit 10", " description send this traffic out here",
          " match ip address prefix-list STEER-HERE", " set local-preference 200",
          f" set community {learned_comm(isp)}", "exit", "!",
          "route-map ISP-IN permit 20", f" description normal routes from {isp}, all else dropped",
          " match ip address prefix-list INTERNET", f" set community {learned_comm(isp)}", "exit", "!"]
    # what the ISP hears: only the anycast prefix, and only while the PoP on this coast has it
    for name, what, extra in (
            ("ISP-OUT", "normal", []),
            ("ISP-OUT-PREPEND", "longer AS path", [f" set as-path prepend {ASN} {ASN} {ASN}"]),
            ("ISP-OUT-BACKUP", "ask the ISP to use us last",
             [f" set community {asn}:{ISP_USE_LAST}"])):
        c += [f"route-map {name} permit 10", f" description {what}",
              " match ip address prefix-list ANYCAST", " match community LOCAL-POP",
              f" set metric {e['med']}"]
        c += extra if name == "ISP-OUT-BACKUP" else [" set community none"] + extra
        c += ["exit", "!"]
    return c + ["route-map ISP-OUT-NONE deny 10", " description announce nothing", "exit", "!"]


def build_isps(cfg, isp_if, user_if):
    """FRR configs of the two ISPs, and the web pages of the anycast servers."""
    for h, n in POPS.items():
        www = cfg / h / "www"
        www.mkdir(parents=True, exist_ok=True)
        (www / "index.html").write_text(f"{h} {n} {SITES[n][0]} {ANYCAST_IP}\n")
        (www / "health").write_text("OK\n")
    peer = {i: next(o for o in ISPS if o != i) for i in ISPS}
    for isp, d in ISPS.items():
        asn, (*cust, (pif, pip, _)) = d["asn"], isp_if[isp]
        far = {n: f"{ip.rsplit('.', 1)[0]}.0" for _, ip, n in cust}
        peer_ip = isp_if[peer[isp]][-1][1]
        c = ["frr version 10.2.1", "frr defaults traditional", f"hostname {isp}",
             "log syslog informational", "service integrated-vtysh-config", "ip forwarding", "!"]
        c += bfd_profiles(ebgp=True, ibgp=False)
        for ifn, ip, n in cust:
            c += [f"interface {ifn}", f" description to customer AS {ASN} {n} {SITES[n][0]}",
                  f" ip address {ip}/31", "exit", "!"]
        c += [f"interface {pif}", f" description to peer {peer[isp]} AS {ISPS[peer[isp]]['asn']}",
              f" ip address {pip}/31", "exit", "!",
              f"interface {user_if[isp]}", f" description to {d['user']}",
              f" ip address {d['net']}.1/24", "exit", "!",
              f"router bgp {asn}", f" bgp router-id {d['net']}.1",
              " no bgp default ipv4-unicast", " bgp log-neighbor-changes"]
        for nb, ras, text in [(ip, ASN, f"customer {n}") for n, ip in far.items()] + [
                (peer_ip, ISPS[peer[isp]]["asn"], f"peer {peer[isp]}")]:
            c += [f" neighbor {nb} remote-as {ras}", f" neighbor {nb} description {text}",
                  f" neighbor {nb} bfd", f" neighbor {nb} bfd profile EBGP"]
        c += [" !", " address-family ipv4 unicast", f"  network {d['net']}.0/24"]
        for ip in far.values():
            c += [f"  neighbor {ip} activate", f"  neighbor {ip} route-map CUSTOMER-IN in",
                  f"  neighbor {ip} route-map CUSTOMER-OUT out", f"  neighbor {ip} maximum-prefix 10"]
        c += [f"  neighbor {peer_ip} activate", f"  neighbor {peer_ip} route-map PEER-IN in",
              f"  neighbor {peer_ip} route-map PEER-OUT out", " exit-address-family", "exit", "!",
              f"ip prefix-list CUSTOMER seq 5 permit {ANYCAST_NET}",
              f"bgp community-list standard USE-LAST seq 5 permit {asn}:{ISP_USE_LAST}",
              f"bgp as-path access-list OWN-AND-CUSTOMER seq 5 permit ^$",
              f"bgp as-path access-list OWN-AND-CUSTOMER seq 10 permit ^{ASN}(_{ASN})*$", "!",
              "route-map CUSTOMER-IN permit 10",
              " description the customer asked us to use this path last",
              " match ip address prefix-list CUSTOMER", " match community USE-LAST",
              f" set local-preference {ISP_USE_LAST}", "exit", "!",
              "route-map CUSTOMER-IN permit 20", " description customer routes beat peer routes",
              " match ip address prefix-list CUSTOMER", " set local-preference 200", "exit", "!",
              "route-map PEER-IN permit 10", " set local-preference 100", "exit", "!",
              "route-map CUSTOMER-OUT permit 10", " description customers get every route", "exit", "!",
              "route-map PEER-OUT permit 10", " description peers get our own and customer routes only",
              " match as-path OWN-AND-CUSTOMER", "exit", "!", "end"]
        (cfg / isp).mkdir(exist_ok=True)
        (cfg / isp / "frr.conf").write_text("\n".join(c) + "\n")


ROLE_TEXT = {"web": "web server", "dns": "DNS server", "client": "client"}


def build_glb(cfg):
    """PowerDNS config and zone, web pages and the clients' resolv.conf."""
    for h in hosts_by_role("web"):
        n = HOSTS[h][0]
        www = cfg / h / "www"
        www.mkdir(parents=True, exist_ok=True)
        (www / "index.html").write_text(f"{h} {n} {SITES[n][0]} {host_ip(h)}\n")
        (www / "health").write_text("OK\n")

    servers = hosts_by_role("dns")
    (cfg / "client").mkdir(exist_ok=True)
    (cfg / "client" / "resolv.conf").write_text(
        "".join(f"nameserver {host_ip(h)}\n" for h in servers) + "options timeout:1 attempts:2\n")

    dns = cfg / "dns"
    dns.mkdir(exist_ok=True)
    (dns / "pdns.conf").write_text(PDNS_CONF)
    (dns / "named.conf").write_text(
        f'zone "{GLB_ZONE}" {{ type master; file "/etc/powerdns/{GLB_ZONE}.zone"; }};\n')
    west = ", ".join(f"'{host_net(h)}.0/24'" for h in GLB_WEST)
    z = [f"$ORIGIN {GLB_ZONE}.", f"$TTL {GLB_TTL}",
         f"@        IN SOA ns1 hostmaster 1 3600 600 86400 {GLB_TTL}"]
    z += [f"@        IN NS  ns{i}" for i, _ in enumerate(servers, 1)]
    z += [f"ns{i}      IN A   {host_ip(h)}" for i, h in enumerate(servers, 1)]
    z += ["", "; Plain records, no steering"]
    z += [f"{h:<8} IN A   {host_ip(h)}" for h in hosts_by_role("web")]
    z += ["", "; Shared by the records below. up(a, b) returns a, or b when a fails its health",
          "; check (GET /health must answer OK). With both down it returns either one.",
          "config   IN LUA LUA (",
          f"  \"primary='{host_ip(GLB_PRIMARY)}' backup='{host_ip(GLB_BACKUP)}' \"",
          "  \"function up(a, b) \"",
          f"  \"return ifurlup('http://{GLB_ZONE}/health', {{{{a}}, {{b}}}}, \"",
          "  \"{stringmatch='OK', timeout=2}) end\" )",
          "", f"; Failover: {GLB_PRIMARY}, and {GLB_BACKUP} when it is down",
          "@        IN LUA A ( \";include('config') return up(primary, backup)\" )",
          "", f"; Weighted: {GLB_WEIGHTS[0]}% {GLB_PRIMARY}, {GLB_WEIGHTS[1]}% {GLB_BACKUP}",
          "weighted IN LUA A ( \";include('config') \"",
          f"  \"return pickwrandom({{{{{GLB_WEIGHTS[0]}, up(primary, backup)[1]}}, \"",
          f"  \"{{{GLB_WEIGHTS[1]}, up(backup, primary)[1]}}}})\" )",
          "", f"; Regional: west coast clients get {GLB_BACKUP}, everyone else {GLB_PRIMARY}",
          "region   IN LUA A ( \";include('config') \"",
          f"  \"if netmask({{{west}}}) then return up(backup, primary) end \"",
          "  \"return up(primary, backup)\" )"]
    (dns / f"{GLB_ZONE}.zone").write_text("\n".join(z) + "\n")


PDNS_CONF = f"""\
# PowerDNS for DNS steering (GLB), the same on every DNS server
launch=bind
bind-config=/etc/powerdns/named.conf
local-address=0.0.0.0
enable-lua-records=yes
# seconds between health checks of the web servers
lua-health-checks-interval={GLB_CHECK}
# the lab has no internet DNS, so skip the online security status lookup
security-poll-suffix=
"""

DAEMONS = """\
zebra=yes
bgpd=yes
isisd=yes
ospfd=no
ospf6d=no
ripd=no
ripngd=no
ldpd=no
pimd=no
staticd=yes
bfdd=yes
fabricd=no

vtysh_enable=yes
zebra_options="  -A 127.0.0.1 -s 90000000"
bgpd_options="   -A 127.0.0.1"
isisd_options="  -A 127.0.0.1"
staticd_options="-A 127.0.0.1"
bfdd_options="   -A 127.0.0.1"
"""

BASEMAP_URL = ("https://naturalearth.s3.amazonaws.com/110m_cultural/"
               "ne_110m_admin_1_states_provinces_lakes.zip")


def state_outlines():
    """US state outlines (Natural Earth 1:110m, public domain), cached in
    .basemap/. Returns [] when pyshp or the network is unavailable."""
    try:
        import shapefile
        d = HERE.parent / ".basemap"
        d.mkdir(exist_ok=True)
        z = d / "ne_110m_states.zip"
        if not z.exists():
            urllib.request.urlretrieve(BASEMAP_URL, z)
        with zipfile.ZipFile(z) as zf:
            nm = {n.rsplit(".", 1)[-1]: n for n in zf.namelist()}
            r = shapefile.Reader(shp=zf.open(nm["shp"]), dbf=zf.open(nm["dbf"]),
                                 shx=zf.open(nm["shx"]))
            rings = []
            for sr in r.shapeRecords():
                rec = sr.record.as_dict()
                if rec.get("iso_a2") != "US" or rec.get("name") in ("Alaska", "Hawaii"):
                    continue
                pts, parts = sr.shape.points, list(sr.shape.parts) + [len(sr.shape.points)]
                rings += [pts[a:b] for a, b in zip(parts, parts[1:])]
            return rings
    except Exception as exc:
        print(f"(basemap skipped: {exc})")
        return []


LABEL_OFF = {"Chicago": (0.4, 1.35), "Boston": (0.9, 1.0), "New York": (2.6, -0.5),
             "Washington DC": (-0.6, -1.3), "Kansas City": (0, 1.3),
             "Nashville": (1.9, 0.5), "Albuquerque": (-3.6, 0.9), "Dallas": (2.6, -0.5),
             "Cleveland": (-0.2, 1.3), "St. Louis": (-0.6, -1.3), "Minneapolis": (0, 1.4),
             "Denver": (0, 1.3), "Houston": (-1.6, -0.9)}


# DC labels are three lines, so they sit further from the node
DC_LABEL_OFF = {"Seattle": (6.6, 0.9), "Chicago": (-1.0, 2.3), "Albuquerque": (-5.4, 1.5),
                "Miami": (-6.8, 0.0)}


# GLB hosts on the drawing: colour, and where the box sits relative to its router
HOST_COLOR = {"web": "#2f855a", "dns": "#6b46c1", "client": "#4a5568"}
HOST_OFF = {"web4": (6.6, 5.0), "web16": (1.0, -4.6), "dns7": (4.6, 3.0),
            "dns17": (4.6, -5.6), "client2": (-6.6, 3.4), "client18": (8.0, -5.6)}
# the ISP edge on the drawing: (lon, lat) of each box
EDGE_POS = {"pop2": (-130.2, 38.4), "isp1": (-129.6, 33.4), "user1": (-131.0, 29.4),
            "pop18": (-65.0, 38.0), "isp2": (-60.6, 41.6), "user2": (-60.6, 45.6)}
ISP_COLOR, POP_COLOR = "#97266d", "#b7791f"
HOST_TITLE = {"web": "web server", "dns": "PowerDNS", "client": "client"}


def draw_edge(ax, pos):
    """The ISPs, their users and the anycast servers, outside the map."""
    def box(name, text, color):
        x, y = EDGE_POS[name]
        ax.text(x, y, text, fontsize=7.5, ha="center", va="center", zorder=7, color="white",
                fontweight="bold", bbox=dict(boxstyle="round,pad=0.45", facecolor=color,
                                             edgecolor="#1a1a1a", lw=1))

    def tag(x, y, text):
        ax.text(x, y, text, fontsize=6.5, color=ISP_COLOR, ha="center", va="center", zorder=6,
                fontweight="bold", bbox=dict(boxstyle="round,pad=0.2", facecolor="white",
                                             edgecolor=ISP_COLOR, lw=0.7))

    def line(a, b, color, **kw):
        ax.plot([a[0], b[0]], [a[1], b[1]], color=color, zorder=3, **{"lw": 2, **kw})

    for h, n in POPS.items():
        line(pos[n], EDGE_POS[h], POP_COLOR)
        box(h, f"{h} (anycast)\n{ANYCAST_IP}", POP_COLOR)
    for k, (n, isp, _) in enumerate(EDGES, start=1):
        a, b = pos[n], EDGE_POS[isp]
        line(a, b, ISP_COLOR)
        tag(a[0] + 0.5 * (b[0] - a[0]), a[1] + 0.5 * (b[1] - a[1]), f"E{k}")
    for isp, d in ISPS.items():
        line(EDGE_POS[isp], EDGE_POS[d["user"]], HOST_COLOR["client"])
        box(isp, f"{isp} (external ISP)\nAS {d['asn']}", ISP_COLOR)
        box(d["user"], f"{d['user']} (internet user)\n{d['net']}.10", HOST_COLOR["client"])
    # the ISP to ISP peering runs around the bottom of the map
    (x1, y1), (x2, y2) = (EDGE_POS[i] for i in ISPS)
    xs = [x1 + 2.8, x1 + 2.8, x2 + 2.6, x2 + 2.6]
    ax.plot(xs, [y1, 22.6, 22.6, y2], color=ISP_COLOR, lw=2, ls=(0, (5, 3)), zorder=1)
    tag((xs[0] + xs[2]) / 2 - 8, 22.6, f"E{len(EDGES) + 1}: ISP to ISP peering, 100.64.{len(EDGES) + 1}.0/31")


def draw():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    pos = {n: (lon, lat) for n, (_, lat, lon) in SITES.items()}
    fig, ax = plt.subplots(figsize=(15.5, 8))
    for ring in state_outlines():
        xs, ys = zip(*ring)
        ax.fill(xs, ys, facecolor="#f3f3f0", edgecolor="#c9c9c4", lw=0.6, zorder=0)
    for k, (a, b, km) in enumerate(LINKS, start=1):
        (x1, y1), (x2, y2) = pos[a], pos[b]
        ax.plot([x1, x2], [y1, y2], color="#1a1a1a", lw=1.8, zorder=1)
        ax.text((x1 + x2) / 2, (y1 + y2) / 2, str(k), fontsize=6.5,
                color="#555555", ha="center", va="center", zorder=2,
                bbox=dict(boxstyle="circle,pad=0.15", facecolor="white",
                          edgecolor="#999999", lw=0.5))
    for n, (x, y) in pos.items():
        dc, rr = n in DCS, n in RRS
        ax.scatter([x], [y], s=760 if dc else 560, marker="s" if dc else "o", zorder=4,
                   c="#2a6fdb" if dc else ("#c05621" if rr else "white"),
                   edgecolors="#1a1a1a", linewidths=1.5)
        ax.text(x, y, n, fontsize=8.5, ha="center", va="center", zorder=5,
                color="white" if (dc or rr) else "#1a1a1a", fontweight="bold")
        name = SITES[n][0]
        dx, dy = (DC_LABEL_OFF if dc else LABEL_OFF).get(name, (0, -1.25))
        txt = f"{name}{' (DC)' if dc else ''}{' (BGP RR)' if rr else ''}\n10.0.0.{num(n)}"
        if dc:
            txt += f"\n{DC_IF} 172.16.{num(n)}.1/24, {dc_comm(n)}"
        ax.text(x + dx, y + dy, txt, fontsize=7.5, ha="center", va="center", zorder=5,
                color="#2a6fdb" if dc else ("#c05621" if rr else "#444444"),
                fontweight="bold" if dc else "normal",
                bbox=dict(facecolor="white", edgecolor="none", alpha=0.75, pad=0.6))
    for h, (n, role) in HOSTS.items():
        x, y = pos[n]
        hx, hy = x + HOST_OFF[h][0], y + HOST_OFF[h][1]
        ax.plot([x, hx], [y, hy], color=HOST_COLOR[role], lw=1.8, zorder=3)
        ax.text(hx, hy, f"{h} ({HOST_TITLE[role]})\n{host_ip(h)}", fontsize=7.5,
                ha="center", va="center", zorder=6, color="white", fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.4", facecolor=HOST_COLOR[role],
                          edgecolor="#1a1a1a", lw=1))
    draw_edge(ax, pos)
    ax.set_title(f"20-node FRR backbone lab ({len(LINKS)} x 100G links), "
                 f"data centers at N1, N4, N16, N20\n"
                 f"IS-IS L2 (area 49.0001, metric = route km)  ·  iBGP AS {ASN}, "
                 f"route reflectors {RRS[0]} Denver and {RRS[1]} Washington DC\n"
                 f"DC networks on {DC_IF} 172.16.<n>.1/24, BGP communities {DC_ALL_COMM} (any DC) "
                 f"+ {ASN}:1<nnn> (that DC)\n"
                 f"DNS steering: {GLB_ZONE} answers with {GLB_PRIMARY}, or {GLB_BACKUP} when "
                 f"{GLB_PRIMARY} is down\n"
                 f"Internet edge: eBGP + BFD to two ISPs, anycast {ANYCAST_IP} at "
                 f"{' and '.join(f'{n} {SITES[n][0]}' for n in POPS.values())}\n"
                 f"(small circles are link numbers; link k uses 10.1.k.0/31, see address_plan.md)",
                 fontsize=12)
    ax.set_xlim(-134.5, -56.5)
    ax.set_ylim(21.5, 50)
    ax.set_aspect(1 / math.cos(math.radians(38)))
    ax.axis("off")
    fig.savefig(HERE / "topology.png", dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    for a, b, k, p, km in check():
        print(f"{a}-{b}: {k} node-disjoint paths, IS-IS best {'-'.join(p)} ({km:,} km)")
    build()
    draw()
    print("wrote", f"{LAB}.clab.yml", "configs/", "address_plan.md", "topology.png", "monitoring/")
