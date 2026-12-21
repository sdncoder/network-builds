#!/usr/bin/env python3
"""Generate the 2-spine, 6-leaf FRR BGP EVPN / VXLAN containerlab lab:
topology file, FRR configs, leaf data-plane scripts, address plan and drawing.

Fabric: spine1-spine2 (AS 65000), leaf1-leaf6 (AS 65001-65006), every leaf
wired to both spines with a 100G /31. eBGP underlay carries the loopbacks
(VTEP addresses); the same eBGP sessions carry l2vpn evpn.
Overlay: two L2 VNIs (10010 = VLAN 10, 10020 = VLAN 20) stretched over all
six leaves, plus an L3 VNI 50001 in VRF TENANT1 for routing between them
(symmetric IRB with a distributed anycast gateway .254 on every leaf).
Hosts: two per leaf, one in each VNI (nicolaka/netshoot, has iperf3).

Run:  python3 build_lab.py      (needs matplotlib)
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = "evpn-vxlan"
IMAGE = "quay.io/frrouting/frr:10.2.1"
HOST_IMAGE = "nicolaka/netshoot:v0.13"
SPINE_ASN = 65000
SPINES = ["spine1", "spine2"]
LEAVES = [f"leaf{i}" for i in range(1, 7)]

# L2 VNIs: vni -> (vlan, bridge, subnet prefix, colour in the drawing)
L2VNIS = {10010: (10, "br10", "192.168.10", "#2a6fdb"),
          10020: (20, "br20", "192.168.20", "#2f9e44")}
VRF, VRF_TABLE, L3VNI = "TENANT1", 1001, 50001
GW_MAC = "00:00:5e:00:01:01"   # anycast gateway MAC, the same on every leaf
GW_HOST = 254                  # anycast gateway address 192.168.x.254
RT = SPINE_ASN                 # route targets 65000:<vni>, set explicitly on every leaf


def num(n):
    return int("".join(c for c in n if c.isdigit()))


def leaf_asn(leaf):
    return SPINE_ASN + num(leaf)


def loopback(n):
    return f"10.0.0.{num(n)}" if n in SPINES else f"10.0.1.{num(n)}"


def hosts():
    """host -> (leaf, leaf port, vni, ip). Leaf n has h(2n-1) in VNI 10010 on
    eth3 and h(2n) in VNI 10020 on eth4; the host number is the last octet."""
    out = {}
    for leaf in LEAVES:
        n = num(leaf)
        for j, vni in enumerate(L2VNIS):
            h = 2 * n - 1 + j
            out[f"h{h}"] = (leaf, f"eth{3 + j}", vni, f"{L2VNIS[vni][2]}.{h}")
    return out


HOSTS = hosts()


def fabric_links():
    """(k, spine, spine_if, spine_ip, leaf, leaf_if, leaf_ip): leaf n eth1 to
    spine1, eth2 to spine2; spine eth n faces leaf n. Link k = 10.1.k.0/31."""
    rows = []
    for leaf in LEAVES:
        for s, spine in enumerate(SPINES, start=1):
            k = 2 * (num(leaf) - 1) + s
            rows.append((k, spine, f"eth{num(leaf)}", f"10.1.{k}.0",
                         leaf, f"eth{s}", f"10.1.{k}.1"))
    return rows


def check(links):
    """Every leaf has one link to each spine, and any two leaves have two
    paths that share no spine (so one spine or one uplink can fail)."""
    for leaf in LEAVES:
        assert sorted(r[1] for r in links if r[4] == leaf) == SPINES, leaf
    for spine in SPINES:
        assert len([r for r in links if r[1] == spine]) == len(LEAVES), spine
    assert len(links) == 12


def frr_head(n):
    return ["frr version 10.2.1", "frr defaults traditional", f"hostname {n}",
            "log syslog informational", "service integrated-vtysh-config",
            "ip forwarding", "!"]


def spine_conf(spine, links):
    lo = loopback(spine)
    c = frr_head(spine)
    c += ["interface lo", f" description {spine} router-id", f" ip address {lo}/32", "exit", "!"]
    mine = [r for r in links if r[1] == spine]
    for k, _, sif, sip, leaf, lif, _ in mine:
        c += [f"interface {sif}",
              f" description to {leaf} {lif} (link {k}, 100G)",
              f" ip address {sip}/31", "exit", "!"]
    c += [f"router bgp {SPINE_ASN}", f" bgp router-id {lo}",
          " no bgp ebgp-requires-policy", " no bgp default ipv4-unicast",
          " bgp log-neighbor-changes",
          " bgp bestpath as-path multipath-relax",
          " neighbor LEAF peer-group", " neighbor LEAF remote-as external",
          " neighbor LEAF timers 3 9"]
    for k, _, _, _, leaf, _, lip in mine:
        c.append(f" neighbor {lip} peer-group LEAF")
        c.append(f" neighbor {lip} description {leaf} AS {leaf_asn(leaf)}")
    c += [" !", " address-family ipv4 unicast", f"  network {lo}/32",
          "  neighbor LEAF activate", "  maximum-paths 8", " exit-address-family",
          " !", " address-family l2vpn evpn",
          # spines carry EVPN routes between leaves but have no VNIs themselves.
          # eBGP keeps the EVPN next hop (the leaf VTEP) unchanged.
          "  neighbor LEAF activate", " exit-address-family", "exit", "!", "end"]
    return c


def leaf_conf(leaf, links):
    lo, asn = loopback(leaf), leaf_asn(leaf)
    c = frr_head(leaf)
    c += [f"vrf {VRF}", f" vni {L3VNI}", "exit-vrf", "!",
          "interface lo", f" description {leaf} router-id and VXLAN VTEP",
          f" ip address {lo}/32", "exit", "!"]
    mine = [r for r in links if r[4] == leaf]
    for k, spine, sif, _, _, lif, lip in mine:
        c += [f"interface {lif}", f" description to {spine} {sif} (link {k}, 100G)",
              f" ip address {lip}/31", "exit", "!"]
    c += [f"router bgp {asn}", f" bgp router-id {lo}",
          " no bgp ebgp-requires-policy", " no bgp default ipv4-unicast",
          " bgp log-neighbor-changes",
          " neighbor SPINE peer-group", f" neighbor SPINE remote-as {SPINE_ASN}",
          " neighbor SPINE timers 3 9"]
    for k, spine, _, sip, _, _, _ in mine:
        c.append(f" neighbor {sip} peer-group SPINE")
        c.append(f" neighbor {sip} description {spine}")
    c += [" !", " address-family ipv4 unicast", f"  network {lo}/32",
          "  neighbor SPINE activate", "  maximum-paths 2", " exit-address-family",
          " !", " address-family l2vpn evpn", "  neighbor SPINE activate",
          "  advertise-all-vni"]
    for vni in L2VNIS:
        c += [f"  vni {vni}", f"   route-target import {RT}:{vni}",
              f"   route-target export {RT}:{vni}", "  exit-vni"]
    c += [" exit-address-family", "exit", "!",
          f"router bgp {asn} vrf {VRF}", f" bgp router-id {lo}",
          " no bgp ebgp-requires-policy", " no bgp default ipv4-unicast", " !",
          " address-family ipv4 unicast", "  redistribute connected", " exit-address-family",
          " !", " address-family l2vpn evpn",
          # type-5 routes for the tenant subnets, so silent hosts are reachable too
          "  advertise ipv4 unicast",
          f"  route-target import {RT}:{L3VNI}", f"  route-target export {RT}:{L3VNI}",
          " exit-address-family", "exit", "!", "end"]
    return c


def leaf_script(leaf):
    """Linux data plane for one leaf: VRF, bridges, VXLAN devices, anycast gateway.
    Run by containerlab exec once the container is up; FRR picks the devices up."""
    vtep = loopback(leaf)
    s = ["#!/bin/sh",
         f"# {leaf}: EVPN/VXLAN data plane, generated by build_lab.py.",
         "# Run by containerlab exec after the container starts; zebra learns the",
         "# devices as they appear and bgpd advertises the VNIs (advertise-all-vni).",
         "set -e", f"VTEP={vtep}", f"GW_MAC={GW_MAC}", "",
         f"# tenant VRF {VRF} and its L3 VNI {L3VNI} (symmetric IRB between the VLANs)",
         f"ip link add {VRF} type vrf table {VRF_TABLE}",
         f"ip link set {VRF} up",
         f"ip link add br{L3VNI} type bridge",
         f"ip link set br{L3VNI} master {VRF}",
         f"ip link add vni{L3VNI} type vxlan id {L3VNI} local $VTEP dstport 4789 nolearning",
         f"ip link set vni{L3VNI} master br{L3VNI}",
         f"ip link set vni{L3VNI} up", f"ip link set br{L3VNI} up", ""]
    for vni, (vlan, br, net, _) in L2VNIS.items():
        port = next(p for h, (lf, p, v, _) in HOSTS.items() if lf == leaf and v == vni)
        s += [f"# VLAN {vlan} = L2 VNI {vni}, {net}.0/24, anycast gateway {net}.{GW_HOST}",
              f"ip link add {br} type bridge",
              f"ip link set {br} master {VRF} address $GW_MAC",
              f"ip addr add {net}.{GW_HOST}/24 dev {br}",
              f"ip link add vni{vni} type vxlan id {vni} local $VTEP dstport 4789 nolearning",
              f"ip link set vni{vni} master {br}",
              f"bridge link set dev vni{vni} neigh_suppress on learning off",
              f"ip link set {port} master {br}",
              f"ip link set vni{vni} up", f"ip link set {br} up", ""]
    return s


def build():
    links = fabric_links()
    check(links)

    t = [f"name: {LAB}", "", "topology:", "  kinds:", "    linux:",
         f"      image: {IMAGE}", "", "  nodes:"]
    for n in SPINES + LEAVES:
        role = (f"spine, AS {SPINE_ASN}" if n in SPINES
                else f"leaf, AS {leaf_asn(n)}, VTEP {loopback(n)}")
        t += [f"    {n}:   # {role}", "      kind: linux", "      binds:",
              "        - configs/daemons:/etc/frr/daemons",
              "        - configs/vtysh.conf:/etc/frr/vtysh.conf",
              f"        - configs/{n}/frr.conf:/etc/frr/frr.conf"]
        if n in LEAVES:
            t += [f"        - configs/{n}/evpn.sh:/root/evpn.sh",
                  "      exec:", "        - sh /root/evpn.sh"]
    for h, (leaf, port, vni, ip) in HOSTS.items():
        vlan, _, net, _ = L2VNIS[vni]
        t += [f"    {h}:   # {leaf} {port}, VLAN {vlan} / VNI {vni}",
              "      kind: linux", f"      image: {HOST_IMAGE}", "      exec:",
              f"        - ip addr add {ip}/24 dev eth1",
              f"        - ip route add 192.168.0.0/16 via {net}.{GW_HOST}"]
    t += ["", "  links:"]
    for k, spine, sif, _, leaf, lif, _ in links:
        t.append(f'    - endpoints: ["{spine}:{sif}", "{leaf}:{lif}"]   # link {k}, 100G')
    for h, (leaf, port, vni, _) in HOSTS.items():
        t.append(f'    - endpoints: ["{leaf}:{port}", "{h}:eth1"]   # VLAN {L2VNIS[vni][0]}')
    (HERE / f"{LAB}.clab.yml").write_text("\n".join(t) + "\n")

    cfg = HERE / "configs"
    cfg.mkdir(exist_ok=True)
    (cfg / "daemons").write_text(DAEMONS)
    (cfg / "vtysh.conf").write_text("service integrated-vtysh-config\n")
    for n in SPINES + LEAVES:
        (cfg / n).mkdir(exist_ok=True)
        conf = spine_conf(n, links) if n in SPINES else leaf_conf(n, links)
        (cfg / n / "frr.conf").write_text("\n".join(conf) + "\n")
        if n in LEAVES:
            (cfg / n / "evpn.sh").write_text("\n".join(leaf_script(n)))

    p = ["# Address plan", "", "## Nodes", "",
         "| Node | Role | ASN | Loopback / VTEP |", "|------|------|-----|-----------------|"]
    for n in SPINES + LEAVES:
        p.append(f"| {n} | {'spine' if n in SPINES else 'leaf'} | "
                 f"{SPINE_ASN if n in SPINES else leaf_asn(n)} | {loopback(n)}/32 |")
    p += ["", "## Fabric links (100G, /31)", "",
          "| Link | Spine side | Spine address | Leaf side | Leaf address |",
          "|------|-----------|---------------|-----------|--------------|"]
    for k, spine, sif, sip, leaf, lif, lip in links:
        p.append(f"| {k} | {spine} {sif} | {sip}/31 | {leaf} {lif} | {lip}/31 |")
    p += ["", "## Hosts", "",
          "| Host | Leaf port | VLAN | VNI | Address | Gateway (anycast) |",
          "|------|-----------|------|-----|---------|---------|"]
    for h, (leaf, port, vni, ip) in HOSTS.items():
        vlan, _, net, _ = L2VNIS[vni]
        p.append(f"| {h} | {leaf} {port} | {vlan} | {vni} | {ip}/24 | {net}.{GW_HOST} |")
    (HERE / "address_plan.md").write_text("\n".join(p) + "\n")
    return links


DAEMONS = """\
zebra=yes
bgpd=yes
isisd=no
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
staticd_options="-A 127.0.0.1"
"""


def draw(links):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    W = 14.0
    pos = {}
    for i, s in enumerate(SPINES):
        pos[s] = (W * (i + 1) / 3, 8.0)
    for i, l in enumerate(LEAVES):
        pos[l] = (1.2 + i * (W - 2.4) / 5, 4.6)
    for h, (leaf, port, vni, _) in HOSTS.items():
        x, _ = pos[leaf]
        pos[h] = (x - 0.55 if port == "eth3" else x + 0.55, 1.4)

    fig, ax = plt.subplots(figsize=(14, 9))

    def box(n, w, hgt, face, edge, lines, color):
        x, y = pos[n]
        ax.add_patch(FancyBboxPatch((x - w / 2, y - hgt / 2), w, hgt, zorder=4,
                                    boxstyle="round,pad=0.05,rounding_size=0.15",
                                    facecolor=face, edgecolor=edge, lw=1.6))
        ax.text(x, y, "\n".join(lines), ha="center", va="center", zorder=5,
                fontsize=8, color=color, linespacing=1.35)

    # fabric links
    for k, spine, sif, sip, leaf, lif, lip in links:
        (x1, y1), (x2, y2) = pos[spine], pos[leaf]
        y1 -= 0.55
        y2 += 0.6
        ax.plot([x1, x2], [y1, y2], color="#1a1a1a" if spine == "spine1" else "#7a3db8",
                lw=1.6, zorder=1)
        t = 0.78
        ax.text(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, str(k), fontsize=6.5,
                ha="center", va="center", zorder=2, color="#555555",
                bbox=dict(boxstyle="circle,pad=0.15", facecolor="white",
                          edgecolor="#999999", lw=0.5))
    # host links
    for h, (leaf, port, vni, _) in HOSTS.items():
        (x1, y1), (x2, y2) = pos[leaf], pos[h]
        ax.plot([x1, x2], [y1 - 0.75, y2 + 0.45], color=L2VNIS[vni][3], lw=2.2, zorder=1)

    # VXLAN overlay band
    ax.add_patch(FancyBboxPatch((0.25, 3.05), W - 0.5, 2.5, zorder=0,
                                boxstyle="round,pad=0.05,rounding_size=0.3",
                                facecolor="#fff6e0", edgecolor="#e0a800", lw=1.0, ls="--"))
    ax.text(W / 2, 3.2, f"VXLAN overlay (UDP 4789): L2 VNI 10010 (VLAN 10), L2 VNI 10020 (VLAN 20), "
            f"L3 VNI {L3VNI} (VRF {VRF}); anycast gateway .{GW_HOST}, MAC {GW_MAC}",
            fontsize=8, color="#8a6500", va="bottom", ha="center", zorder=3,
            bbox=dict(facecolor="#fff6e0", edgecolor="none", pad=1))

    for s in SPINES:
        box(s, 2.6, 1.1, "#c05621", "#1a1a1a",
            [s, f"AS {SPINE_ASN}", f"lo {loopback(s)}"], "white")
    for l in LEAVES:
        box(l, 2.0, 1.5, "#1f3b73", "#1a1a1a",
            [l, f"AS {leaf_asn(l)}", f"VTEP {loopback(l)}", "VNI 10010, 10020"], "white")
    for h, (leaf, port, vni, ip) in HOSTS.items():
        box(h, 1.0, 0.9, "white", L2VNIS[vni][3],
            [h, f".{ip.rsplit('.', 1)[1]}", f"VLAN {L2VNIS[vni][0]}"], L2VNIS[vni][3])

    from matplotlib.lines import Line2D
    leg = [Line2D([0], [0], color="#1a1a1a", lw=1.6, label="leaf eth1 to spine1 (100G)"),
           Line2D([0], [0], color="#7a3db8", lw=1.6, label="leaf eth2 to spine2 (100G)"),
           Line2D([0], [0], color=L2VNIS[10010][3], lw=2.2,
                  label="VLAN 10 / VNI 10010, 192.168.10.0/24 (leaf eth3)"),
           Line2D([0], [0], color=L2VNIS[10020][3], lw=2.2,
                  label="VLAN 20 / VNI 10020, 192.168.20.0/24 (leaf eth4)")]
    ax.legend(handles=leg, loc="upper center", bbox_to_anchor=(0.5, 0.02), ncol=2,
              fontsize=8, frameon=False)
    ax.set_title("2-spine, 6-leaf FRR BGP EVPN / VXLAN lab (12 x 100G fabric links, 12 hosts)\n"
                 f"eBGP underlay: spines AS {SPINE_ASN}, leaves AS 65001-65006, "
                 "loopbacks 10.0.0.x (spine) / 10.0.1.x (leaf VTEP)\n"
                 "l2vpn evpn on the same eBGP sessions; symmetric IRB with distributed "
                 "anycast gateway\n(small circles are link numbers; link k uses 10.1.k.0/31, "
                 "spine .0, leaf .1; see address_plan.md)", fontsize=11.5)
    ax.set_xlim(0, W)
    ax.set_ylim(0.5, 9)
    ax.axis("off")
    fig.savefig(HERE / "topology.png", dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    links = build()
    draw(links)
    print("wrote", f"{LAB}.clab.yml", "configs/", "address_plan.md", "topology.png")
