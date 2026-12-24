#!/usr/bin/env python3
"""Generate the 20-node, 4-DC FRR containerlab lab: topology file, FRR configs,
address plan and drawing.

The nodes, metros and 34 links come from the NetworkX model in
sdncoder/network-graphs, 20node-4dc-model/backbone_20node_model.py
(report.txt there lists the same links and km). Data centers sit at
N1 Seattle, N4 Chicago, N16 Albuquerque and N20 Miami. DNS servers, web servers
and clients for DNS steering (GLB) hang off six of the routers, see HOSTS.

Run:  python3 build_lab.py      (needs networkx and matplotlib; pyshp for state outlines)
"""
import ipaddress
import math
import os
import urllib.request
import zipfile
from pathlib import Path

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

    # containerlab topology
    t = [f"name: {LAB}", "", "topology:", "  kinds:", "    linux:",
         f"      image: {IMAGE}", "", "  nodes:"]
    for n in NODES:
        role = "data center" if n in DCS else ("transit, BGP RR" if n in RRS else "transit")
        t += [f"    {n}:   # {SITES[n][0]}, {role}", "      kind: linux", "      binds:",
              "        - configs/daemons:/etc/frr/daemons",
              "        - configs/vtysh.conf:/etc/frr/vtysh.conf",
              f"        - configs/{n}/frr.conf:/etc/frr/frr.conf"]
        # dummy interfaces (the DC network and any extras); zebra adds the
        # address from frr.conf as soon as the interface appears
        dummies = ([DC_IF] if n in DCS else []) + [ifn for ifn, _ in EXTRA_IFS.get(n, [])]
        if dummies:
            t.append("      exec:")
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
              f"        - ip route add 10.0.0.0/8 via {host_net(h)}.1"]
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
    t += ["", "  links:"]
    for k, a, ia, _, b, ib, _, km in link_rows:
        t.append(f'    - endpoints: ["{a}:{ia}", "{b}:{ib}"]   # link {k}, '
                 f'{SITES[a][0]} - {SITES[b][0]}, {km} km')
    for h, (n, role) in HOSTS.items():
        t.append(f'    - endpoints: ["{n}:{host_if[h]}", "{h}:eth1"]   # {ROLE_TEXT[role]}, '
                 f'{host_net(h)}.0/24')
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
        c += [f"router bgp {ASN}", f" bgp router-id {lo}",
              " no bgp default ipv4-unicast", " bgp log-neighbor-changes"]
        if n in RRS:
            c.append(f" bgp cluster-id 10.0.0.255")
        c += [" neighbor IBGP peer-group", f" neighbor IBGP remote-as {ASN}",
              " neighbor IBGP update-source lo"]
        peers = [p for p in NODES if p != n] if n in RRS else list(RRS)
        for p in peers:
            c.append(f" neighbor 10.0.0.{num(p)} peer-group IBGP")
        nets = [f"172.16.{i}.0/24"] + [str(ipaddress.ip_interface(ip).network)
                                       for _, ip in EXTRA_IFS.get(n, [])]
        nets += [f"{host_net(h)}.0/24" for h, (r, _) in HOSTS.items() if r == n]
        c += [" !", " address-family ipv4 unicast"]
        for net in nets:
            rmap = "DC-BACKUP" if net in DR_BACKUP.get(n, []) else "DC-NETWORK"
            c.append(f"  network {net}" + (f" route-map {rmap}" if n in DCS else ""))
        c.append("  neighbor IBGP activate")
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
        c.append("end")
        (cfg / n).mkdir(exist_ok=True)
        (cfg / n / "frr.conf").write_text("\n".join(c) + "\n")

    build_glb(cfg)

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
    (HERE / "address_plan.md").write_text("\n".join(rows) + "\n")
    return ifaces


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
bfdd=no
fabricd=no

vtysh_enable=yes
zebra_options="  -A 127.0.0.1 -s 90000000"
bgpd_options="   -A 127.0.0.1"
isisd_options="  -A 127.0.0.1"
staticd_options="-A 127.0.0.1"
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
            "dns17": (6.0, -3.6), "client2": (-1.2, -4.6), "client18": (5.2, -2.6)}
HOST_TITLE = {"web": "web server", "dns": "PowerDNS", "client": "client"}


def draw():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    pos = {n: (lon, lat) for n, (_, lat, lon) in SITES.items()}
    fig, ax = plt.subplots(figsize=(13, 8))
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
    ax.set_title(f"20-node FRR backbone lab ({len(LINKS)} x 100G links), "
                 f"data centers at N1, N4, N16, N20\n"
                 f"IS-IS L2 (area 49.0001, metric = route km)  ·  iBGP AS {ASN}, "
                 f"route reflectors {RRS[0]} Denver and {RRS[1]} Washington DC\n"
                 f"DC networks on {DC_IF} 172.16.<n>.1/24, BGP communities {DC_ALL_COMM} (any DC) "
                 f"+ {ASN}:1<nnn> (that DC)\n"
                 f"DNS steering: {GLB_ZONE} answers with {GLB_PRIMARY}, or {GLB_BACKUP} when "
                 f"{GLB_PRIMARY} is down\n"
                 f"(small circles are link numbers; link k uses 10.1.k.0/31, see address_plan.md)",
                 fontsize=12)
    ax.set_xlim(-126, -66)
    ax.set_ylim(23.5, 50)
    ax.set_aspect(1 / math.cos(math.radians(38)))
    ax.axis("off")
    fig.savefig(HERE / "topology.png", dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    for a, b, k, p, km in check():
        print(f"{a}-{b}: {k} node-disjoint paths, IS-IS best {'-'.join(p)} ({km:,} km)")
    build()
    draw()
    print("wrote", f"{LAB}.clab.yml", "configs/", "address_plan.md", "topology.png")
