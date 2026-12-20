# 10node-backbone-frr

10-node backbone lab built with FRR routers in containerlab. Runs on the lab host from [Orb setup](../README.md#orb-setup) (OrbStack VM `clab`, image `quay.io/frrouting/frr:10.2.1`).

![10-node FRR backbone](topology.png)

## Design

| Item | Value |
|------|-------|
| Routers | R1 to R10, FRR 10.2.1, containerlab kind `linux` |
| Links | 17 point-to-point links, /31 addressing `10.1.<link>.0/31` |
| Links per node | R1, R5, R6, R10, R3, R8: 3 links. R2, R4, R7, R9: 4 links |
| Loopbacks | `10.0.0.<n>/32` (router ID, BGP peering address) |
| IGP | IS-IS level-2 only, area `49.0001`, NET `49.0001.0000.0000.00<nn>.00`, wide metrics, point-to-point circuits, loopback passive |
| BGP | iBGP AS 65000, route reflectors R3 and R8 (each peers with all 9 others), clients peer with both RRs from their loopback |
| BGP prefixes | each router announces `172.16.<n>.0/24` (static blackhole route, a stand-in for customer space) |

Layout: two rows of five routers joined by rungs, with an X cross at each end so the corner routers also get 3 links. Every router has at least 3 links, so any single link failure leaves each router with 2 paths.

## Files

| File | What |
|------|------|
| `backbone10.clab.yml` | containerlab topology |
| `configs/R<n>/frr.conf` | FRR config per router (interfaces, IS-IS, BGP) |
| `configs/daemons` | enables zebra, isisd, bgpd, staticd |
| `configs/vtysh.conf` | integrated vtysh config |
| `address_plan.md` | every link with interface and address |
| `topology.png` | topology drawing |
| `build_lab.py` | generates all of the above. Change `LINKS` or `RRS` and run `python3 build_lab.py` |

## Run it (inside the OrbStack VM)

```bash
orb -m clab                                   # shell into the Ubuntu VM
git clone https://github.com/sdncoder/network-builds.git
cd network-builds/10node-backbone-frr
sudo containerlab deploy -t backbone10.clab.yml
sudo containerlab inspect -t backbone10.clab.yml   # 10 nodes, state running
```

Give it about 30 seconds for IS-IS and BGP to come up.

## Check it

```bash
sudo docker exec -it clab-backbone10-R1 vtysh     # FRR shell on R1 (exit to leave)
```

Inside vtysh:

```
show isis neighbor              # R1: 3 adjacencies (R2, R6, R7), state Up
show isis route                 # all 10 loopbacks and 17 link subnets
show ip route isis
show bgp ipv4 unicast summary   # R1: 2 peers (10.0.0.3, 10.0.0.8), 9 prefixes each
show bgp ipv4 unicast           # 172.16.1.0/24 to 172.16.10.0/24
show ip route bgp
```

On a route reflector (`clab-backbone10-R3` or `-R8`), `show bgp ipv4 unicast summary` shows 9 peers.

Reachability, loopback to loopback across the backbone:

```bash
sudo docker exec clab-backbone10-R1 ping -c3 -I 10.0.0.1 10.0.0.10
sudo docker exec clab-backbone10-R6 ping -c3 -I 10.0.0.6 10.0.0.5
```

(The 172.16.x.0/24 prefixes are blackholes, so they show up in BGP but do not answer ping.)

## Fail a link

Take down R1's links to R2 and R7, then watch IS-IS move R1's traffic onto R1-R6:

```bash
sudo docker exec clab-backbone10-R1 ip link set eth1 down
sudo docker exec clab-backbone10-R1 ip link set eth3 down
sudo docker exec clab-backbone10-R1 vtysh -c 'show ip route 10.0.0.10'   # now via eth2 (R6)
sudo docker exec clab-backbone10-R1 ping -c3 -I 10.0.0.1 10.0.0.10
sudo docker exec clab-backbone10-R1 ip link set eth1 up
sudo docker exec clab-backbone10-R1 ip link set eth3 up
```

## Tear down

```bash
sudo containerlab destroy -t backbone10.clab.yml --cleanup
```

## Address plan

| Link | A side | A address | B side | B address |
|------|--------|-----------|--------|-----------|
| 1 | R1 eth1 | 10.1.1.0/31 | R2 eth1 | 10.1.1.1/31 |
| 2 | R2 eth2 | 10.1.2.0/31 | R3 eth1 | 10.1.2.1/31 |
| 3 | R3 eth2 | 10.1.3.0/31 | R4 eth1 | 10.1.3.1/31 |
| 4 | R4 eth2 | 10.1.4.0/31 | R5 eth1 | 10.1.4.1/31 |
| 5 | R6 eth1 | 10.1.5.0/31 | R7 eth1 | 10.1.5.1/31 |
| 6 | R7 eth2 | 10.1.6.0/31 | R8 eth1 | 10.1.6.1/31 |
| 7 | R8 eth2 | 10.1.7.0/31 | R9 eth1 | 10.1.7.1/31 |
| 8 | R9 eth2 | 10.1.8.0/31 | R10 eth1 | 10.1.8.1/31 |
| 9 | R1 eth2 | 10.1.9.0/31 | R6 eth2 | 10.1.9.1/31 |
| 10 | R2 eth3 | 10.1.10.0/31 | R7 eth3 | 10.1.10.1/31 |
| 11 | R3 eth3 | 10.1.11.0/31 | R8 eth3 | 10.1.11.1/31 |
| 12 | R4 eth3 | 10.1.12.0/31 | R9 eth3 | 10.1.12.1/31 |
| 13 | R5 eth2 | 10.1.13.0/31 | R10 eth2 | 10.1.13.1/31 |
| 14 | R1 eth3 | 10.1.14.0/31 | R7 eth4 | 10.1.14.1/31 |
| 15 | R2 eth4 | 10.1.15.0/31 | R6 eth3 | 10.1.15.1/31 |
| 16 | R4 eth4 | 10.1.16.0/31 | R10 eth3 | 10.1.16.1/31 |
| 17 | R5 eth3 | 10.1.17.0/31 | R9 eth4 | 10.1.17.1/31 |
