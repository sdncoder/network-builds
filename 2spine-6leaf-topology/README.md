# 2spine-6leaf-topology

2-spine, 6-leaf data center fabric with FRR routers in containerlab, running **BGP EVPN over VXLAN**. Two spines and six leaves, every leaf wired to both spines with a 100G link, an eBGP underlay, EVPN on the same eBGP sessions, and two hosts per leaf so there is traffic to send across the overlay. Runs on the lab host from [Orb setup](../README.md#orb-setup) (OrbStack VM `clab`, image `quay.io/frrouting/frr:10.2.1`).

![2-spine 6-leaf EVPN/VXLAN lab](topology.png)

## Quick start (inside the OrbStack VM)

```bash
orb -m clab                                        # shell into the Ubuntu VM
cd network-builds && git pull                      # get the latest lab files
cd 2spine-6leaf-topology
sudo containerlab deploy -t evpn-vxlan.clab.yml    # wait about 30 s for BGP
sudo -v && ./open_fabric.sh                        # vtysh on all 8 nodes in tmux
```

`open_fabric.sh` opens one tmux window with 8 panes, one per FRR node:

| Pane | Node | Role | ASN | Loopback / VTEP |
|------|------|------|-----|-----------------|
| top 1 | spine1 | spine | 65000 | 10.0.0.1 |
| top 2 | spine2 | spine | 65000 | 10.0.0.2 |
| top 3 | leaf1 | leaf (h1, h2) | 65001 | 10.0.1.1 |
| top 4 | leaf2 | leaf (h3, h4) | 65002 | 10.0.1.2 |
| bottom 1 | leaf3 | leaf (h5, h6) | 65003 | 10.0.1.3 |
| bottom 2 | leaf4 | leaf (h7, h8) | 65004 | 10.0.1.4 |
| bottom 3 | leaf5 | leaf (h9, h10) | 65005 | 10.0.1.5 |
| bottom 4 | leaf6 | leaf (h11, h12) | 65006 | 10.0.1.6 |

The first time only, also run `sudo docker pull nicolaka/netshoot:v0.13` (host image) and `sudo apt install -y tmux`. Details in [Run it](#run-it-inside-the-orbstack-vm) and [Open up all fabric nodes](#open-up-all-fabric-nodes).

## Design

| Item | Value |
|------|-------|
| Spines | spine1, spine2: FRR 10.2.1, AS 65000, loopbacks 10.0.0.1 and 10.0.0.2 |
| Leaves | leaf1 to leaf6: FRR 10.2.1, AS 65001 to 65006, loopback 10.0.1.n (router ID and VXLAN VTEP) |
| Fabric links | 12 x 100G, leaf eth1 to spine1, leaf eth2 to spine2, spine eth n faces leaf n. Link k uses `10.1.k.0/31` (spine .0, leaf .1) |
| Underlay | eBGP, numbered /31 sessions. Each router announces its loopback; leaves load-balance over both spines (`maximum-paths 2`). Timers 3/9 s |
| Overlay control plane | `l2vpn evpn` on the same eBGP sessions. Spines only relay EVPN routes (no VNIs on the spines); eBGP keeps the leaf VTEP as the next hop |
| L2 VNIs | VNI 10010 = VLAN 10, `192.168.10.0/24`. VNI 10020 = VLAN 20, `192.168.20.0/24`. Both on all six leaves, ARP suppression on |
| L3 VNI | VNI 50001 in VRF `TENANT1` (table 1001): symmetric IRB for routing between VLAN 10 and VLAN 20 |
| Gateway | distributed anycast gateway on every leaf: `192.168.10.254` and `192.168.20.254`, MAC `00:00:5e:00:01:01` |
| Route targets | set explicitly to `65000:<vni>` (65000:10010, 65000:10020, 65000:50001), because auto-derived RTs would carry each leaf's own AS |
| Hosts | h1 to h12, `nicolaka/netshoot:v0.13` (multi-arch, has ping and iperf3). Leaf n has h(2n-1) on eth3 in VLAN 10 and h(2n) on eth4 in VLAN 20; the host number is its last octet |

A leaf's data plane is plain Linux: a VRF, one bridge per VNI with a VXLAN device in it, and the host port. `configs/leafN/evpn.sh` builds it and containerlab runs it with `exec:` once the leaf is up; zebra picks the devices up and `advertise-all-vni` announces them.

### Hosts

| Leaf | VLAN 10 / VNI 10010 (eth3) | VLAN 20 / VNI 10020 (eth4) |
|------|----------------------------|----------------------------|
| leaf1 | h1 192.168.10.1 | h2 192.168.20.2 |
| leaf2 | h3 192.168.10.3 | h4 192.168.20.4 |
| leaf3 | h5 192.168.10.5 | h6 192.168.20.6 |
| leaf4 | h7 192.168.10.7 | h8 192.168.20.8 |
| leaf5 | h9 192.168.10.9 | h10 192.168.20.10 |
| leaf6 | h11 192.168.10.11 | h12 192.168.20.12 |

Each host has a route for `192.168.0.0/16` via its anycast gateway and keeps its containerlab management default route.

## Files

| File | What |
|------|------|
| `evpn-vxlan.clab.yml` | containerlab topology: 2 spines, 6 leaves, 12 hosts, 24 links |
| `configs/<node>/frr.conf` | FRR config per spine and leaf (interfaces, eBGP underlay, EVPN, tenant VRF) |
| `configs/leafN/evpn.sh` | Linux data plane per leaf: VRF, bridges, VXLAN devices, anycast gateway, host ports |
| `configs/daemons` | enables zebra, bgpd, staticd |
| `configs/vtysh.conf` | integrated vtysh config |
| `address_plan.md` | loopbacks, ASNs, every fabric link and every host |
| `topology.png` | the drawing above |
| `open_fabric.sh` | tmux script: vtysh on spine1, spine2 and leaf1 to leaf6 in 8 panes (see [Open up all fabric nodes](#open-up-all-fabric-nodes)) |
| `build_lab.py` | generates all of the above. Change `LEAVES`, `L2VNIS` or the addressing and run `python3 build_lab.py` (needs `matplotlib`) |

## Run it (inside the OrbStack VM)

8 FRR containers and 12 small hosts use about 1 GB of memory.

```bash
orb -m clab                                   # shell into the Ubuntu VM
cd network-builds && git pull                 # or: git clone https://github.com/sdncoder/network-builds.git
cd 2spine-6leaf-topology
sudo docker pull nicolaka/netshoot:v0.13      # host image, once
sudo containerlab deploy -t evpn-vxlan.clab.yml
sudo containerlab inspect -t evpn-vxlan.clab.yml   # 20 nodes, state running
```

The deploy output shows each leaf's `exec` (`sh /root/evpn.sh`); it should print nothing else. Give it about 30 seconds for BGP to come up.

## Wake all hosts

Leaves learn a host's MAC and IP only when the host sends traffic, and a quiet host's MAC ages out after about 5 minutes. If a MAC or IP is missing on a leaf, have every host ping its anycast gateway (from the OrbStack VM):

```bash
for i in $(seq 1 12); do
  gw=$([ $((i%2)) = 1 ] && echo 192.168.10.254 || echo 192.168.20.254)
  echo "h$i: $(sudo docker exec clab-evpn-vxlan-h$i ping -c2 $gw | grep loss)"
done
```

Every host should show `0% packet loss`. Odd hosts are in VLAN 10 / VNI 10010, even hosts in VLAN 20 / VNI 10020. Then, on any leaf:

```
show evpn mac vni all                # 1 local and 5 remote host MACs per L2 VNI
show evpn arp-cache vni all          # the IP for each MAC
```

## Check it

```bash
sudo docker exec -it clab-evpn-vxlan-leaf1 vtysh
```

Inside vtysh on a leaf:

```
show bgp summary                     # IPv4 and L2VPN EVPN: 2 peers (spine1, spine2), Established
show ip route bgp                    # 5 other leaf loopbacks, each via both spines (ECMP)
show evpn vni                        # 10010 and 10020 L2 with 5 remote VTEPs; 50001 L3 in TENANT1
show evpn mac vni 10010              # local host MAC on eth3, remote MACs with their VTEP
show bgp l2vpn evpn route type multicast   # type-3 (IMET) from all 6 VTEPs
show bgp l2vpn evpn route type macip       # type-2 MAC/IP of the hosts
show bgp l2vpn evpn route type prefix      # type-5 for 192.168.10.0/24 and 192.168.20.0/24
show bgp vrf TENANT1 ipv4 unicast
show ip route vrf TENANT1            # remote host /32s via the L3 VNI
```

On a spine, `show bgp l2vpn evpn summary` shows 6 leaves, and `show bgp l2vpn evpn` lists every leaf's routes with the leaf VTEP as next hop.

Kernel side, on a leaf:

```bash
sudo docker exec clab-evpn-vxlan-leaf1 ip -d link show vni10010        # vxlan id 10010 local 10.0.1.1 dstport 4789
sudo docker exec clab-evpn-vxlan-leaf1 bridge fdb show dev vni10010    # remote MACs and 00:00:00:00:00:00 flood entries per VTEP
sudo docker exec clab-evpn-vxlan-leaf1 ip -br addr show vrf TENANT1    # br10 .254, br20 .254
```

## Open up all fabric nodes

`open_fabric.sh` opens vtysh on both spines and all six leaves in one tmux window, 8 panes in two rows, with the node name on each pane's border:

```
spine1 | spine2 | leaf1 | leaf2
leaf3  | leaf4  | leaf5 | leaf6
```

```bash
sudo apt install -y tmux        # once, if needed
sudo -v                         # cache sudo so the 8 panes don't each prompt
./open_fabric.sh                # from 2spine-6leaf-topology/, after deploy
```

Run it again to re-attach. `CMD=bash ./open_fabric.sh` opens a shell on each node instead of vtysh. Make the terminal window wide (about 200 columns) so 4 panes fit side by side.

| tmux keys | What |
|-----------|------|
| `Ctrl-b` + arrow | move between panes |
| `Ctrl-b z` | zoom the current pane (again to restore) |
| `Ctrl-b :setw synchronize-panes on` | type into all 8 nodes at once, for example `show bgp summary` or `show evpn vni` (`off` to stop) |
| `Ctrl-b d` | detach; `./open_fabric.sh` or `tmux attach -t fabric` to come back |
| `tmux kill-session -t fabric` | close all 8 |

## Send traffic

Same VLAN across the fabric (bridged over VXLAN):

```bash
sudo docker exec clab-evpn-vxlan-h1 ping -c3 192.168.10.11     # h1 leaf1 to h11 leaf6, VNI 10010
sudo docker exec clab-evpn-vxlan-h2 ping -c3 192.168.20.12     # h2 leaf1 to h12 leaf6, VNI 10020
sudo docker exec clab-evpn-vxlan-h1 ping -c3 192.168.10.254    # anycast gateway on leaf1
```

Between VLANs (routed by the leaves over L3 VNI 50001):

```bash
sudo docker exec clab-evpn-vxlan-h1 ping -c3 192.168.20.12     # h1 VLAN 10 leaf1 to h12 VLAN 20 leaf6
sudo docker exec clab-evpn-vxlan-h1 traceroute -n 192.168.20.12
```

iperf3 across the fabric:

```bash
sudo docker exec -d clab-evpn-vxlan-h11 iperf3 -s
sudo docker exec clab-evpn-vxlan-h1 iperf3 -c 192.168.10.11 -t 10
```

## Fail a spine

Take down every leaf's link to spine1; traffic moves to spine2:

```bash
for n in 1 2 3 4 5 6; do sudo docker exec clab-evpn-vxlan-leaf$n ip link set eth1 down; done
sleep 10
sudo docker exec clab-evpn-vxlan-leaf1 vtysh -c 'show ip route 10.0.1.6'   # only via 10.1.2.0 eth2 (spine2)
sudo docker exec clab-evpn-vxlan-h1 ping -c3 192.168.10.11
for n in 1 2 3 4 5 6; do sudo docker exec clab-evpn-vxlan-leaf$n ip link set eth1 up; done
```

## Tear down

```bash
sudo containerlab destroy -t evpn-vxlan.clab.yml --cleanup
```

## Notes

- **No `ebgp-requires-policy`.** Every `router bgp` has `no bgp ebgp-requires-policy`, so eBGP routes flow without route-maps whatever FRR defaults are loaded.
- **Explicit route targets.** With a different AS per leaf, auto-derived RTs would be `65001:10010`, `65002:10010` and so on. The configs set `65000:<vni>` on every leaf so imports match.
- **Data plane is built after FRR starts.** `evpn.sh` runs from containerlab `exec`, after FRR has loaded its config; FRR holds the `vrf TENANT1` / `vni 50001` config until the VRF appears. If you edit `evpn.sh`, redeploy (`destroy` then `deploy`) rather than running it twice, since the devices already exist.
- **Test status.** Not yet run in containerlab. Checked with FRR 8.4 in Linux network namespaces (see below); the L3 VNI part could not be checked there.

## How it was checked

The generated configs were loaded with FRR 8.4 into 8 Linux network namespaces wired as in `evpn-vxlan.clab.yml`, with 12 host namespaces, and each leaf's `evpn.sh` run after FRR had loaded. All 12 eBGP sessions came up in IPv4 and L2VPN EVPN; each leaf had the 5 other leaf loopbacks over both spines (ECMP); both L2 VNIs showed 5 remote VTEPs with type-3 routes from every leaf and the leaf VTEP kept as next hop through the spines; hosts pinged each other across leaves in VLAN 10 (h1 to h11, h3 to h9) and VLAN 20 (h2 to h12), with type-2 MACs installed in the VXLAN FDB; and with every leaf's spine1 link down, the loopbacks moved to spine2 and h1 to h11 still pinged.

The test kernel has no VRF support, so the `TENANT1` / L3 VNI 50001 lines were left out there and routing between VLAN 10 and VLAN 20 (symmetric IRB) is unverified until it runs in containerlab.

## Address plan

### Nodes

| Node | Role | ASN | Loopback / VTEP |
|------|------|-----|-----------------|
| spine1 | spine | 65000 | 10.0.0.1/32 |
| spine2 | spine | 65000 | 10.0.0.2/32 |
| leaf1 | leaf | 65001 | 10.0.1.1/32 |
| leaf2 | leaf | 65002 | 10.0.1.2/32 |
| leaf3 | leaf | 65003 | 10.0.1.3/32 |
| leaf4 | leaf | 65004 | 10.0.1.4/32 |
| leaf5 | leaf | 65005 | 10.0.1.5/32 |
| leaf6 | leaf | 65006 | 10.0.1.6/32 |

### Fabric links (100G, /31)

| Link | Spine side | Spine address | Leaf side | Leaf address |
|------|-----------|---------------|-----------|--------------|
| 1 | spine1 eth1 | 10.1.1.0/31 | leaf1 eth1 | 10.1.1.1/31 |
| 2 | spine2 eth1 | 10.1.2.0/31 | leaf1 eth2 | 10.1.2.1/31 |
| 3 | spine1 eth2 | 10.1.3.0/31 | leaf2 eth1 | 10.1.3.1/31 |
| 4 | spine2 eth2 | 10.1.4.0/31 | leaf2 eth2 | 10.1.4.1/31 |
| 5 | spine1 eth3 | 10.1.5.0/31 | leaf3 eth1 | 10.1.5.1/31 |
| 6 | spine2 eth3 | 10.1.6.0/31 | leaf3 eth2 | 10.1.6.1/31 |
| 7 | spine1 eth4 | 10.1.7.0/31 | leaf4 eth1 | 10.1.7.1/31 |
| 8 | spine2 eth4 | 10.1.8.0/31 | leaf4 eth2 | 10.1.8.1/31 |
| 9 | spine1 eth5 | 10.1.9.0/31 | leaf5 eth1 | 10.1.9.1/31 |
| 10 | spine2 eth5 | 10.1.10.0/31 | leaf5 eth2 | 10.1.10.1/31 |
| 11 | spine1 eth6 | 10.1.11.0/31 | leaf6 eth1 | 10.1.11.1/31 |
| 12 | spine2 eth6 | 10.1.12.0/31 | leaf6 eth2 | 10.1.12.1/31 |

### Hosts

| Host | Leaf port | VLAN | VNI | Address | Gateway (anycast) |
|------|-----------|------|-----|---------|---------|
| h1 | leaf1 eth3 | 10 | 10010 | 192.168.10.1/24 | 192.168.10.254 |
| h2 | leaf1 eth4 | 20 | 10020 | 192.168.20.2/24 | 192.168.20.254 |
| h3 | leaf2 eth3 | 10 | 10010 | 192.168.10.3/24 | 192.168.10.254 |
| h4 | leaf2 eth4 | 20 | 10020 | 192.168.20.4/24 | 192.168.20.254 |
| h5 | leaf3 eth3 | 10 | 10010 | 192.168.10.5/24 | 192.168.10.254 |
| h6 | leaf3 eth4 | 20 | 10020 | 192.168.20.6/24 | 192.168.20.254 |
| h7 | leaf4 eth3 | 10 | 10010 | 192.168.10.7/24 | 192.168.10.254 |
| h8 | leaf4 eth4 | 20 | 10020 | 192.168.20.8/24 | 192.168.20.254 |
| h9 | leaf5 eth3 | 10 | 10010 | 192.168.10.9/24 | 192.168.10.254 |
| h10 | leaf5 eth4 | 20 | 10020 | 192.168.20.10/24 | 192.168.20.254 |
| h11 | leaf6 eth3 | 10 | 10010 | 192.168.10.11/24 | 192.168.10.254 |
| h12 | leaf6 eth4 | 20 | 10020 | 192.168.20.12/24 | 192.168.20.254 |
