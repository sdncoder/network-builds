# 20node-topology

20-node, 4-data-center backbone lab with FRR routers in containerlab. The topology is the NetworkX model in [sdncoder/network-graphs `20node-4dc-model/`](https://github.com/sdncoder/network-graphs/tree/main/20node-4dc-model): 20 US metros, 34 x 100G links, data centers at **N1 Seattle, N4 Chicago, N16 Albuquerque, N20 Miami**, each with exactly 4 links and at least 2 node-disjoint paths to every other DC. Runs on the lab host from [Orb setup](../README.md#orb-setup) (OrbStack VM `clab`, image `quay.io/frrouting/frr:10.2.1`).

![20-node FRR backbone](topology.png)

## Design

| Item | Value |
|------|-------|
| Routers | N1 to N20 (same names as the model), FRR 10.2.1, containerlab kind `linux` |
| Data centers | N1 Seattle, N4 Chicago, N16 Albuquerque, N20 Miami: 4 links each |
| Links | 34 point-to-point links, /31 addressing `10.1.<link>.0/31`. Transit nodes have 3 or 4 links |
| Loopbacks | `10.0.0.<n>/32` (router ID, BGP peering address) |
| IGP | IS-IS level-2 only, area `49.0001`, NET `49.0001.0000.0000.00<nn>.00`, wide metrics, point-to-point circuits, loopback passive |
| IS-IS metric | each link's route km from the model (for example N1-N7 = 2133), so IS-IS picks the model's shortest-km paths |
| BGP | iBGP AS 65000, route reflectors **N7 Denver** (west) and **N17 Washington DC** (east), shared cluster-id 10.0.0.255. Each RR peers with all 19 others; clients peer with both RRs from their loopback |
| BGP prefixes | each router announces `172.16.<n>.0/24` (static blackhole route, a stand-in for customer or DC space) |

The route reflectors are transit nodes with 4 links each, one per coast, so losing one RR or the links around it leaves every client with the other. Neither is a data center.

## Expected IS-IS paths between data centers

With metric = route km, these are the best paths (checked in a test run, see below):

| DC pair | IS-IS best path | Route km |
|---------|-----------------|----------|
| N1-N4 | N1 - N7 - N10 - N11 - N4 | 4,901 |
| N1-N16 | N1 - N7 - N16 | 2,833 |
| N1-N20 | N1 - N7 - N16 - N8 - N9 - N20 | 6,555 |
| N4-N16 | N4 - N12 - N8 - N16 | 2,922 |
| N4-N20 | N4 - N13 - N14 - N20 | 2,550 |
| N16-N20 | N16 - N8 - N9 - N20 | 3,722 |

Two of these differ from the model's primary paths because plain IS-IS lets a path cross another DC, which the model's diverse-path rule does not: N1-N20 runs through N16 Albuquerque, and N16-N20 takes Dallas-Houston rather than the model's 5-hop primary. Pinning DC-to-DC traffic to the model's A/B paths needs traffic engineering (for example SR-MPLS policies), which this lab does not do yet.

## Notes

- **Shortest paths can cross a DC.** Plain IS-IS lets a DC-to-DC path transit another DC, which the model's diverse-path rule does not allow. N1-N20 (Seattle to Miami) runs through N16 Albuquerque, and N16-N20 takes Dallas-Houston instead of the model's primary. Pinning DC traffic to the model's two diverse paths needs traffic engineering (for example SR-MPLS policies), not in this lab yet.
- **IS-IS config order matters.** FRR rejects an interface `isis metric` above 63 until `metric-style wide` is set, so each `frr.conf` puts `router isis CORE` before the interfaces. Keep that order if you edit the configs by hand.
- **Route reflectors** are N7 Denver and N17 Washington DC: transit nodes, one per coast, not data centers. Change `RRS` in `build_lab.py` to move them.
- **Test status.** Checked with FRR 8.4 in Linux network namespaces (see [How it was checked](#how-it-was-checked)); not yet run in containerlab.

## Files

| File | What |
|------|------|
| `backbone20.clab.yml` | containerlab topology (node and link comments give metro and km) |
| `configs/N<n>/frr.conf` | FRR config per router (IS-IS, interfaces, BGP) |
| `configs/daemons` | enables zebra, isisd, bgpd, staticd |
| `configs/vtysh.conf` | integrated vtysh config |
| `address_plan.md` | every link with interface, address and km |
| `topology.png` | topology on the US map; small circles are link numbers |
| `build_lab.py` | generates all of the above and re-checks the model's rules (DC degree 4, 2 disjoint paths per DC pair). Change `LINKS` or `RRS` and run `python3 build_lab.py` (needs `networkx matplotlib pyshp`) |

In each `frr.conf`, `router isis CORE` comes before the interfaces on purpose: FRR rejects an interface metric above 63 until `metric-style wide` is set.

## Run it (inside the OrbStack VM)

20 FRR containers use about 1 to 2 GB of memory, well inside the VM's 8 GB.

```bash
orb -m clab                                   # shell into the Ubuntu VM
cd network-builds && git pull                 # or: git clone https://github.com/sdncoder/network-builds.git
cd 20node-topology
sudo containerlab deploy -t backbone20.clab.yml
sudo containerlab inspect -t backbone20.clab.yml   # 20 nodes, state running
```

Give it about 60 seconds for IS-IS and BGP to come up.

## Check it

```bash
sudo docker exec -it clab-backbone20-N1 vtysh     # FRR shell on N1 Seattle (exit to leave)
```

Inside vtysh:

```
show isis neighbor              # N1: 4 adjacencies (N2, N3, N6, N7), state Up
show isis route                 # 19 other loopbacks plus the link subnets
show ip route isis
show bgp ipv4 unicast summary   # N1: 2 peers (10.0.0.7, 10.0.0.17), 19 prefixes each
show bgp ipv4 unicast           # 172.16.1.0/24 to 172.16.20.0/24
```

On a route reflector (`clab-backbone20-N7` or `-N17`), `show bgp ipv4 unicast summary` shows 19 peers.

## Open up data center nodes

To watch all four data centers at once, open vtysh on N1, N4, N16 and N20 in a 2x2 tmux grid. Save this as `open_dc_nodes.sh` inside the VM (install tmux first if needed: `sudo apt install -y tmux`):

```bash
#!/bin/bash
# open_dc_nodes.sh: vtysh into the four data center nodes in a 2x2 tmux grid
LAB=clab-backbone20
NODES=(N1 N4 N16 N20)   # Seattle, Chicago, Albuquerque, Miami
S=backbone

tmux new-session -d -s $S "sudo docker exec -it $LAB-${NODES[0]} vtysh"
tmux split-window -h -t $S "sudo docker exec -it $LAB-${NODES[1]} vtysh"
tmux split-window -v -t $S:0.0 "sudo docker exec -it $LAB-${NODES[2]} vtysh"
tmux split-window -v -t $S:0.1 "sudo docker exec -it $LAB-${NODES[3]} vtysh"
tmux select-layout -t $S tiled
tmux attach -t $S
```

```bash
chmod +x open_dc_nodes.sh
sudo -v                 # cache sudo once so the panes don't each prompt
./open_dc_nodes.sh
```

Change `NODES=(...)` to open any other four routers, for example the route reflectors `(N7 N17 N1 N20)`.

| tmux keys | What |
|-----------|------|
| `Ctrl-b` + arrow | move between panes |
| `Ctrl-b z` | zoom the current pane (again to restore) |
| `Ctrl-b :setw synchronize-panes on` | type into all four nodes at once, for example `show isis neighbor` (`off` to stop) |
| `Ctrl-b d` | detach; `tmux attach -t backbone` to come back |
| `tmux kill-session -t backbone` | close all four |

DC to DC reachability, loopback to loopback:

```bash
sudo docker exec clab-backbone20-N1 ping -c3 -I 10.0.0.1 10.0.0.20     # Seattle to Miami
sudo docker exec clab-backbone20-N4 ping -c3 -I 10.0.0.4 10.0.0.16     # Chicago to Albuquerque
sudo docker exec clab-backbone20-N1 vtysh -c 'show ip route 10.0.0.20'
```

(The 172.16.x.0/24 prefixes are blackholes, so they show up in BGP but do not answer ping.)

## Fail a link

Take down Seattle's link to Denver (N1 eth4, link 4) and Denver's link to Albuquerque (N7 eth4, link 16). The N1-N16 path moves from N1 - N7 - N16 (2,833 km) to the diverse path N1 - N3 - N5 - N16 (3,446 km):

```bash
sudo docker exec clab-backbone20-N1 ip link set eth4 down
sudo docker exec clab-backbone20-N7 ip link set eth4 down
sleep 10
sudo docker exec clab-backbone20-N1 vtysh -c 'show ip route 10.0.0.16'   # now via eth2 (N3 Los Angeles), metric 3456
sudo docker exec clab-backbone20-N1 ping -c3 -I 10.0.0.1 10.0.0.16
sudo docker exec clab-backbone20-N1 ip link set eth4 up
sudo docker exec clab-backbone20-N7 ip link set eth4 up
```

## Tear down

```bash
sudo containerlab destroy -t backbone20.clab.yml --cleanup
```

## How it was checked

Not yet run in containerlab. The generated configs were loaded with FRR 8.4 into 20 Linux network namespaces wired as in `backbone20.clab.yml`: every router had all its IS-IS adjacencies up, 19 BGP routes and full IS-IS routes; the RRs had 19 established peers; the DC-to-DC paths matched the table above; loopback pings worked; and the link failure above moved N1-N16 onto N1 - N3 - N5 - N16.

## Address plan

| Link | A side | A address | B side | B address | Route km (IS-IS metric) |
|------|--------|-----------|--------|-----------|------|
| 1 | N1 Seattle eth1 | 10.1.1.0/31 | N2 San Francisco eth1 | 10.1.1.1/31 | 1,422 |
| 2 | N1 Seattle eth2 | 10.1.2.0/31 | N3 Los Angeles eth1 | 10.1.2.1/31 | 2,010 |
| 3 | N1 Seattle eth3 | 10.1.3.0/31 | N6 Salt Lake City eth1 | 10.1.3.1/31 | 1,464 |
| 4 | N1 Seattle eth4 | 10.1.4.0/31 | N7 Denver eth1 | 10.1.4.1/31 | 2,133 |
| 5 | N2 San Francisco eth2 | 10.1.5.0/31 | N3 Los Angeles eth2 | 10.1.5.1/31 | 727 |
| 6 | N2 San Francisco eth3 | 10.1.6.0/31 | N6 Salt Lake City eth2 | 10.1.6.1/31 | 1,254 |
| 7 | N3 Los Angeles eth3 | 10.1.7.0/31 | N5 Phoenix eth1 | 10.1.7.1/31 | 747 |
| 8 | N4 Chicago eth1 | 10.1.8.0/31 | N11 Minneapolis eth1 | 10.1.8.1/31 | 742 |
| 9 | N4 Chicago eth2 | 10.1.9.0/31 | N12 St. Louis eth1 | 10.1.9.1/31 | 549 |
| 10 | N4 Chicago eth3 | 10.1.10.0/31 | N13 Nashville eth1 | 10.1.10.1/31 | 832 |
| 11 | N4 Chicago eth4 | 10.1.11.0/31 | N15 Cleveland eth1 | 10.1.11.1/31 | 643 |
| 12 | N5 Phoenix eth2 | 10.1.12.0/31 | N8 Dallas eth1 | 10.1.12.1/31 | 1,850 |
| 13 | N5 Phoenix eth3 | 10.1.13.0/31 | N16 Albuquerque eth1 | 10.1.13.1/31 | 689 |
| 14 | N6 Salt Lake City eth3 | 10.1.14.0/31 | N7 Denver eth2 | 10.1.14.1/31 | 775 |
| 15 | N7 Denver eth3 | 10.1.15.0/31 | N10 Kansas City eth1 | 10.1.15.1/31 | 1,165 |
| 16 | N7 Denver eth4 | 10.1.16.0/31 | N16 Albuquerque eth2 | 10.1.16.1/31 | 700 |
| 17 | N8 Dallas eth2 | 10.1.17.0/31 | N9 Houston eth1 | 10.1.17.1/31 | 471 |
| 18 | N8 Dallas eth3 | 10.1.18.0/31 | N12 St. Louis eth2 | 10.1.18.1/31 | 1,146 |
| 19 | N8 Dallas eth4 | 10.1.19.0/31 | N16 Albuquerque eth3 | 10.1.19.1/31 | 1,227 |
| 20 | N9 Houston eth2 | 10.1.20.0/31 | N10 Kansas City eth2 | 10.1.20.1/31 | 1,353 |
| 21 | N9 Houston eth3 | 10.1.21.0/31 | N20 Miami eth1 | 10.1.21.1/31 | 2,024 |
| 22 | N10 Kansas City eth3 | 10.1.22.0/31 | N11 Minneapolis eth2 | 10.1.22.1/31 | 861 |
| 23 | N10 Kansas City eth4 | 10.1.23.0/31 | N16 Albuquerque eth4 | 10.1.23.1/31 | 1,507 |
| 24 | N11 Minneapolis eth3 | 10.1.24.0/31 | N19 Boston eth1 | 10.1.24.1/31 | 2,345 |
| 25 | N12 St. Louis eth3 | 10.1.25.0/31 | N13 Nashville eth2 | 10.1.25.1/31 | 531 |
| 26 | N13 Nashville eth3 | 10.1.26.0/31 | N14 Atlanta eth1 | 10.1.26.1/31 | 449 |
| 27 | N14 Atlanta eth2 | 10.1.27.0/31 | N17 Washington DC eth1 | 10.1.27.1/31 | 1,135 |
| 28 | N14 Atlanta eth3 | 10.1.28.0/31 | N20 Miami eth2 | 10.1.28.1/31 | 1,269 |
| 29 | N15 Cleveland eth2 | 10.1.29.0/31 | N17 Washington DC eth2 | 10.1.29.1/31 | 635 |
| 30 | N15 Cleveland eth3 | 10.1.30.0/31 | N19 Boston eth2 | 10.1.30.1/31 | 1,149 |
| 31 | N17 Washington DC eth3 | 10.1.31.0/31 | N18 New York eth1 | 10.1.31.1/31 | 425 |
| 32 | N17 Washington DC eth4 | 10.1.32.0/31 | N20 Miami eth3 | 10.1.32.1/31 | 1,939 |
| 33 | N18 New York eth2 | 10.1.33.0/31 | N19 Boston eth3 | 10.1.33.1/31 | 398 |
| 34 | N18 New York eth3 | 10.1.34.0/31 | N20 Miami eth4 | 10.1.34.1/31 | 2,285 |
