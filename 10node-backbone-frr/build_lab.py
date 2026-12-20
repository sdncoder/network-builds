#!/usr/bin/env python3
"""Generate the 10-node FRR containerlab lab: topology file, FRR configs and drawing.

Run:  python3 build_lab.py      (needs matplotlib for the drawing)
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = "backbone10"
IMAGE = "quay.io/frrouting/frr:10.2.1"
ASN = 65000
RRS = ("R3", "R8")            # BGP route reflectors

NODES = [f"R{i}" for i in range(1, 11)]

# Two rows of five (R1-R5 top, R6-R10 bottom), rungs between rows,
# and X-crosses at each end so every node has at least 3 links.
LINKS = [
    ("R1", "R2"), ("R2", "R3"), ("R3", "R4"), ("R4", "R5"),       # top row
    ("R6", "R7"), ("R7", "R8"), ("R8", "R9"), ("R9", "R10"),      # bottom row
    ("R1", "R6"), ("R2", "R7"), ("R3", "R8"), ("R4", "R9"), ("R5", "R10"),  # rungs
    ("R1", "R7"), ("R2", "R6"),                                   # west cross
    ("R4", "R10"), ("R5", "R9"),                                  # east cross
]

POS = {f"R{i}": (i - 1, 1) for i in range(1, 6)}
POS.update({f"R{i}": (i - 6, 0) for i in range(6, 11)})


def num(n):
    return int(n[1:])


def build():
    # interface + address plan
    ifaces = {n: [] for n in NODES}   # (ifname, ip/31, peer, peer_if, link_no)
    link_rows = []
    for k, (a, b) in enumerate(LINKS, start=1):
        ia, ib = f"eth{len(ifaces[a]) + 1}", f"eth{len(ifaces[b]) + 1}"
        net = f"10.1.{k}"
        ifaces[a].append((ia, f"{net}.0/31", b, ib, k))
        ifaces[b].append((ib, f"{net}.1/31", a, ia, k))
        link_rows.append((k, a, ia, f"{net}.0", b, ib, f"{net}.1"))

    for n in NODES:
        assert len(ifaces[n]) >= 3, n

    # containerlab topology
    t = [f"name: {LAB}", "", "topology:", "  kinds:", "    linux:",
         f"      image: {IMAGE}", "", "  nodes:"]
    for n in NODES:
        t += [f"    {n}:", "      kind: linux", "      binds:",
              "        - configs/daemons:/etc/frr/daemons",
              "        - configs/vtysh.conf:/etc/frr/vtysh.conf",
              f"        - configs/{n}/frr.conf:/etc/frr/frr.conf"]
    t += ["", "  links:"]
    for a, b in LINKS:
        ia = next(i for i in ifaces[a] if i[2] == b)[0]
        ib = next(i for i in ifaces[b] if i[2] == a)[0]
        t.append(f'    - endpoints: ["{a}:{ia}", "{b}:{ib}"]')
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
             "ip forwarding", "!",
             f"ip route 172.16.{i}.0/24 blackhole", "!",
             "interface lo", f" ip address {lo}/32", " ip router isis CORE",
             " isis passive", "exit", "!"]
        for ifn, ip, peer, pif, k in ifaces[n]:
            c += [f"interface {ifn}", f" description to {peer} {pif} (link {k})",
                  f" ip address {ip}", " ip router isis CORE",
                  " isis network point-to-point", " isis circuit-type level-2-only",
                  "exit", "!"]
        c += ["router isis CORE", f" net 49.0001.0000.0000.{i:04d}.00",
              " is-type level-2-only", " metric-style wide",
              " log-adjacency-changes", "exit", "!"]
        c += [f"router bgp {ASN}", f" bgp router-id {lo}",
              " no bgp default ipv4-unicast", " bgp log-neighbor-changes",
              " neighbor IBGP peer-group", f" neighbor IBGP remote-as {ASN}",
              " neighbor IBGP update-source lo"]
        peers = [p for p in NODES if p != n] if n in RRS else list(RRS)
        for p in peers:
            c.append(f" neighbor 10.0.0.{num(p)} peer-group IBGP")
        c += [" !", " address-family ipv4 unicast",
              f"  network 172.16.{i}.0/24", "  neighbor IBGP activate"]
        if n in RRS:
            c.append("  neighbor IBGP route-reflector-client")
        c += [" exit-address-family", "exit", "!", "end"]
        (cfg / n).mkdir(exist_ok=True)
        (cfg / n / "frr.conf").write_text("\n".join(c) + "\n")

    # address plan as markdown, used in README
    rows = ["| Link | A side | A address | B side | B address |",
            "|------|--------|-----------|--------|-----------|"]
    for k, a, ia, ipa, b, ib, ipb in link_rows:
        rows.append(f"| {k} | {a} {ia} | {ipa}/31 | {b} {ib} | {ipb}/31 |")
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


def draw(ifaces):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 5.6))
    pos = {n: (x * 2.6, y * 3.0) for n, (x, y) in POS.items()}
    for a, b in LINKS:
        (x1, y1), (x2, y2) = pos[a], pos[b]
        ax.plot([x1, x2], [y1, y2], color="#4a5568", lw=2.2, zorder=1)
        k = LINKS.index((a, b)) + 1
        ia = next(i for i in ifaces[a] if i[2] == b)[0]
        ib = next(i for i in ifaces[b] if i[2] == a)[0]
        for (xs, ys), (xe, ye), lab in (((x1, y1), (x2, y2), ia), ((x2, y2), (x1, y1), ib)):
            ax.text(xs + (xe - xs) * 0.24, ys + (ye - ys) * 0.24, lab, fontsize=7.5,
                    ha="center", va="center", color="#2d3748",
                    bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none"), zorder=3)
        f = 0.36 if (x1 != x2 and y1 != y2) else 0.5   # keep X-cross labels apart
        ax.text(x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, f"10.1.{k}.0/31", fontsize=7, color="#718096",
                ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.1", fc="#f7fafc", ec="none"), zorder=2)
    for n, (x, y) in pos.items():
        rr = n in RRS
        ax.scatter([x], [y], s=1900, c="#c05621" if rr else "#2b6cb0", zorder=4,
                   edgecolors="white", linewidths=2)
        ax.text(x, y + 0.08, n, color="white", fontsize=12, fontweight="bold",
                ha="center", va="center", zorder=5)
        ax.text(x, y - 0.22, f"10.0.0.{num(n)}", color="white", fontsize=6.5,
                ha="center", va="center", zorder=5)
        off = 0.62 if y > 0 else -0.62
        ax.text(x, y + off, f"172.16.{num(n)}.0/24" + ("\nBGP RR" if rr else ""),
                fontsize=8, ha="center", va="center", color="#c05621" if rr else "#2d3748")
    ax.set_title(f"10-node FRR backbone lab ({len(LINKS)} links)\n"
                 f"IS-IS L2 (area 49.0001) underlay  ·  iBGP AS {ASN}, route reflectors "
                 f"{RRS[0]} and {RRS[1]}", fontsize=12)
    ax.set_xlim(-1.3, 11.7)
    ax.set_ylim(-1.2, 4.2)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(HERE / "topology.png", dpi=150)


if __name__ == "__main__":
    ifs = build()
    draw(ifs)
    print("wrote", f"{LAB}.clab.yml", "configs/", "address_plan.md", "topology.png")
