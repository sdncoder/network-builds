# Monitoring: Prometheus and Grafana for the 20-node lab

Live dashboards for the [20-node lab](../README.md): a map with link state and load, IS-IS neighbors, BGP and BFD sessions, traffic on every link, and alerts. Runs in the same OrbStack VM as the lab. **The lab itself does not change**, so you can start and stop monitoring whenever you like.

![Overview with N7-N10 down](overview.png)

*N7-N10 is down. The 80 Mb/s test flow from San Francisco to Chicago has moved to the path through Los Angeles, Phoenix, Dallas and St. Louis.*

## Set it up

You need the lab host from [Orb setup](../../README.md#orb-setup). Run everything inside the VM (`orb -m clab`).

**1. Get the files and check Docker Compose.** The containerlab installer normally includes it.

```bash
cd network-builds && git pull
sudo docker compose version
```

If the second command fails: `sudo apt install -y docker-compose-plugin`.

**2. Deploy the lab, if it isn't running.** Monitoring joins the running routers, so the lab comes first.

```bash
cd 20node-topology
sudo containerlab deploy -t backbone20.clab.yml
```

**3. Start monitoring.** The first time, this downloads five images.

```bash
cd monitoring
sudo docker compose up -d --force-recreate
```

**4. Open Grafana on the Mac:** http://localhost:3000. If that does not load, try http://clab.orb.local:3000.

The overview is the home page and needs no login. To edit, sign in as `admin` / `admin`. After about a minute it should show **20 routers, 34 links, 78 BGP and 78 BFD sessions**, all green.

> **After every `containerlab deploy`, run step 3 again.** The exporters live inside the routers' namespaces, and a deploy makes new ones. Until you do, every router shows as down. Your history is kept.

## The dashboards

**20-node overview.** Click a router on the map to open it.

| Panel | What it tells you |
|-------|-------------------|
| Top row | how many routers, links, BGP and BFD sessions are up, and how many there should be |
| Map | link color: red is down, gray is idle, brighter blue is busier (the busier direction counts). A router is red when FRR does not answer |
| Active alerts | what is wrong now, by router, neighbor and link number |
| Sessions down | IS-IS, BGP and BFD over time, to see what broke first and when it came back |
| Busiest links | the 8 busiest link directions in the time range |
| Every link | state, traffic both ways, errors and drops. Link numbers match the [address plan](../address_plan.md) |

**20-node router.** Pick a router at the top left: its traffic per interface, IS-IS neighbors, BGP sessions with prefixes in and out, errors and drops, route count and SPF runs.

![Router dashboard for N7](router.png)

BGP sessions are counted at each of our routers, so a session inside the backbone counts twice: 74 iBGP ends plus 4 eBGP sessions to the ISPs.

## Try it

**1. Send traffic** from client2 in San Francisco to web4 in Chicago, 80 Mb/s for 10 minutes:

```bash
sudo docker exec -d clab-backbone20-web4 iperf3 -s
sudo docker exec -d clab-backbone20-client2 iperf3 -c 172.16.104.10 -b 80M -t 600
```

The path N2 - N6 - N7 - N10 - N11 - N4 turns blue.

**2. Fail a link on that path**, N7-N10:

```bash
sudo docker exec clab-backbone20-N7 vtysh -c 'conf t' -c 'interface eth3' -c 'shutdown'
```

Within about 10 seconds the link is red, and within about 20 the alerts are listed. The traffic moves to N2 - N3 - N5 - N8 - N12 - N4. BGP stays up, because IS-IS finds the new path first.

**3. Bring it back:**

```bash
sudo docker exec clab-backbone20-N7 vtysh -c 'conf t' -c 'interface eth3' -c 'no shutdown'
```

**4. Freeze a whole router**, then wake it up:

```bash
sudo docker pause clab-backbone20-N12
sudo docker unpause clab-backbone20-N12
```

Use `pause`, not `docker stop` or `docker restart`: those remove the router's links, and only a new deploy brings them back.

## How it works

```
each router N1..N20                     shared
  frr_exporter   :9342  BGP, BFD, routes  ─┐
  node_exporter  :9100  interfaces        ─┼─> Prometheus :9090 ──> Grafana :3000
lab-exporter     :9343  IS-IS, names      ─┘   every 5 s, keeps 7 days
```

| Container | How many | What it does |
|-----------|----------|--------------|
| [frr_exporter](https://github.com/tynany/frr_exporter) | 20 | reads BGP, BFD and route counts from FRR's own sockets, the way vtysh does |
| [node_exporter](https://github.com/prometheus/node_exporter) | 20 | reads the interface counters in the router's network namespace |
| lab-exporter ([`lab_exporter.py`](lab_exporter.py)) | 1 | IS-IS, which frr_exporter does not have, for all routers. Also names each interface and BGP peer, so a graph says `N7 > N10` and not `eth3` |
| Prometheus | 1 | stores the metrics and works out rates and alerts ([`rules.yml`](prometheus/rules.yml)) |
| Grafana | 1 | the dashboards |

All 43 containers together used about 700 MB of memory in the test, on top of about 2 GB for the lab.

### Alerts

They show in Grafana and at http://localhost:9090/alerts. Nothing is sent by mail or chat.

| Alert | When | Wait |
|-------|------|------|
| `RouterDown` | FRR or its exporter does not answer | 10 s |
| `IsisNeighborDown` | a neighbor that should be there is not Up. Both ends report it | 5 s |
| `BgpSessionDown` | a BGP session is not Established | 5 s |
| `ExporterDown` | another exporter does not answer | 15 s |

### Queries to start from

Use these at http://localhost:9090, or in Grafana under Explore (sign in first):

```
lab:interface_tx_bps{name="N7 > N10"}             # traffic on one link direction, bit/s
topk(5, lab:interface_tx_bps{kind="isp"})         # traffic out to the ISPs
isis_neighbor_up == 0                             # missing IS-IS neighbors
lab:bgp_session_up{node="N2"}                     # N2's BGP sessions
frr_bgp_peer_prefixes_received_count_total{node="N7"}
```

## Change it

Everything except `lab_exporter.py`, this README and the pictures is generated. Change `build_monitoring.py` (scrape time, versions, panels) or `build_lab.py` (the lab), then:

```bash
python3 build_lab.py                              # in 20node-topology, needs networkx matplotlib pyshp
cd monitoring && sudo docker compose up -d --force-recreate
```

You can edit a dashboard in Grafana to try something, but it can't be saved over the generated one. Save a copy under another name, or put the change in `build_monitoring.py`.

| File | What |
|------|------|
| `docker-compose.yml` | all the containers |
| `prometheus/` | scrape config, targets, rates and alerts |
| `grafana/` | data source and the two dashboards |
| `lab.json` | what each interface and BGP peer is, for lab-exporter |

## Stop it

```bash
sudo docker compose down          # keeps the history
sudo docker compose down -v       # deletes the history and any dashboards you made
```

Either order works with `containerlab destroy`. Containerlab leaves its `clab` network in place while monitoring uses it.

## If it doesn't work

| What you see | Do this |
|--------------|---------|
| `No such container: clab-backbone20-N…` at start | deploy the lab first (step 2) |
| `network clab declared as external, but could not be found` | the same: deploy the lab first |
| Every router is red after a deploy | run step 3 again |
| `port is already allocated` | something else in the VM uses 3000 or 9090. Change the left number in `ports:`, for example `"3001:3000"` |
| Panels are empty | open http://localhost:9090/targets. All 41 targets should be `UP`, and it shows the error for any that is not |
| No IS-IS data, but BGP is fine | `sudo docker compose logs lab-exporter` |
| BGP and BFD are empty, but traffic is fine | `sudo docker compose logs n1-frr` |

## Limits to know about

- **Load is in bit/s, not percent of 100G.** The lab links are virtual and carry what the VM's processors can move.
- **Rates are averages over 20 seconds**, so a shorter burst looks smaller and a failure shows as a slope.
- **A failure shorter than 5 seconds can go unseen.** For failover times, use the tools in the [lab README](../README.md) such as `anycast_watch`.
- **The two ISP routers are not monitored**, as in real life. You see them from our side: the eBGP sessions on N2, N3, N18 and N19.
- **For the lab only.** Ports 3000 and 9090 listen on all of the VM's interfaces with a default password, and the exporters get extra rights (`SYS_PTRACE`, and the VM's process list for lab-exporter) to read FRR's sockets.

## How it was checked

On an x86 cloud machine with containerlab 0.83.0, FRR 10.2.1 and the image versions in `docker-compose.yml`, with the full lab running: all 41 targets up and the counts above; the link failure under [Try it](#try-it); three routers frozen at once; and the lab destroyed and deployed again with monitoring running. That machine has no dummy interfaces, so `dc0` and `loop44` were stand-ins there.

**Not yet run in the OrbStack VM.** All five images have an arm64 build for Apple silicon.
