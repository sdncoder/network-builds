#!/usr/bin/env python3
"""Generate the 20-node, 4-DC FRR containerlab lab: topology file, FRR configs,
address plan and drawing.

The nodes, metros and 34 links come from the NetworkX model in
sdncoder/network-graphs, 20node-4dc-model/backbone_20node_model.py
(report.txt there lists the same links and km). Data centers sit at
N1 Seattle, N4 Chicago, N16 Albuquerque and N20 Miami.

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
    t += ["", "  links:"]
    for k, a, ia, _, b, ib, _, km in link_rows:
        t.append(f'    - endpoints: ["{a}:{ia}", "{b}:{ib}"]   # link {k}, '
                 f'{SITES[a][0]} - {SITES[b][0]}, {km} km')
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

    rows = ["| Link | A side | A address | B side | B address | Route km (IS-IS metric) |",
            "|------|--------|-----------|--------|-----------|------|"]
    for k, a, ia, ipa, b, ib, ipb, km in link_rows:
        rows.append(f"| {k} | {a} {SITES[a][0]} {ia} | {ipa}/31 | "
                    f"{b} {SITES[b][0]} {ib} | {ipb}/31 | {km:,} |")
    (HERE / "address_plan.md").write_text("\n".join(rows) + "\n")
    return ifaces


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
    ax.set_title(f"20-node FRR backbone lab ({len(LINKS)} x 100G links), "
                 f"data centers at N1, N4, N16, N20\n"
                 f"IS-IS L2 (area 49.0001, metric = route km)  ·  iBGP AS {ASN}, "
                 f"route reflectors {RRS[0]} Denver and {RRS[1]} Washington DC\n"
                 f"DC networks on {DC_IF} 172.16.<n>.1/24, BGP communities {DC_ALL_COMM} (any DC) "
                 f"+ {ASN}:1<nnn> (that DC)\n"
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
