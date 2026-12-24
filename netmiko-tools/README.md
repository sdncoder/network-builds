# netmiko-tools

Read and change the FRR routers of a running containerlab lab from Python on the Mac, using [Netmiko](https://github.com/ktbyers/netmiko). Works with all three labs in this repo, with no change to the labs.

The routers have no SSH server, so Netmiko logs in to the OrbStack VM and opens the router's shell from there:

![How the code reaches the routers](connectivity.png)

OrbStack already runs that SSH server and keeps its key in `~/.orbstack/ssh/id_ed25519` ([OrbStack docs](https://docs.orbstack.dev/machines/ssh)), so there is no password to set up.

## Set up (on the Mac, not in the VM)

```bash
git clone https://github.com/sdncoder/network-builds.git    # or git pull in an existing clone
cd network-builds/netmiko-tools
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Check the SSH login on its own first. This should print `root`:

```bash
ssh root@clab@orb whoami
```

## Use it

With a lab deployed:

```bash
./clab_netmiko.py nodes                                          # running routers
./clab_netmiko.py show -n N1,N4 "show isis neighbor"             # some routers
./clab_netmiko.py show -n all "show bgp ipv4 unicast summary"    # every router

./clab_netmiko.py config -n N1 --dry-run "interface eth1" "isis metric 5000"
./clab_netmiko.py config -n N1 "interface eth1" "isis metric 5000"
./clab_netmiko.py config -n N1,N4 -f changes.txt                 # config lines from a file
```

`config` prints what changed in the running config:

```
--- N1 before
+++ N1 after
@@ -19,5 +19,5 @@
  ip router isis CORE
  isis circuit-type level-2-only
- isis metric 1422
+ isis metric 5000
  isis network point-to-point
 exit
```

It stops at the first line a router rejects. The lines before it stay applied and are shown. If more than one lab is running, add `--lab backbone10`, `--lab backbone20` or `--lab evpn-vxlan`.

## Ping and traceroute

```bash
./clab_netmiko.py ping -n N1 N20                          # Seattle to Miami, loopback to loopback
./clab_netmiko.py ping -n N1 172.16.20.1 -s dc0 -c 10     # Seattle DC network to Miami DC network
./clab_netmiko.py ping -n all N20 -c 2                    # can every router reach Miami?
./clab_netmiko.py traceroute -n N1 N20
./clab_netmiko.py ping --lab evpn-vxlan -n h1 192.168.20.2    # the EVPN hosts work too
```

| Option | What |
|--------|------|
| `-n` | where to run it: one node, several, or `all` |
| destination | an IPv4 address, or a node name. A name means that router's loopback (`eth1` on a host), and the source is then the sender's loopback too |
| `-s` | source: an address, or an interface such as `dc0` (its address is used) |
| `-c` | number of pings, default 5 |

These run the container's own `ping` and `traceroute`, not vtysh. `show` refuses `ping`, because vtysh's `ping` never stops by itself. From Python, use `ping(node, "172.16.20.1", source="dc0")` and `traceroute(node, "172.16.20.1")` with a node from `find_nodes()`. `ping` raises `LabError` when nothing answers.

## Use it from your own Python

```python
from clab_netmiko import connect, find_nodes

with connect("N1") as router:                       # a normal Netmiko connection
    print(router.send_command("show ip route isis"))
    router.send_config_set(["interface eth4", "shutdown"])

for node in find_nodes("all"):
    with connect(node) as router:
        print(node.name, router.send_command("show isis neighbor"))
```

`fail_link.py` is a complete example: it shuts Seattle to Denver in the 20-node lab, shows Seattle's route to Albuquerque move, and restores the link.

## Time a DNS failover

`glb_failover.py` tests the [DNS steering](../20node-topology/README.md#dns-steering-glb) in the 20-node lab. It watches both clients, breaks web4 in Chicago for 20 seconds, repairs it, and prints how long the DNS servers and the users took to move to web16 in Albuquerque and back.

```bash
./glb_failover.py                # stop the web server; the network stays up
./glb_failover.py --fail link    # shut N4's port to web4 through Netmiko
./glb_failover.py -v             # also print every sample
```

```
===== client2 =====
                                  to web16    back to web4
DNS answer from 172.16.107.10     0.9 s       under 1 s
DNS answer from 172.16.117.10     1.4 s       1.2 s
User, reusing DNS until TTL       3.6 s       3.5 s
Failed web requests: 7 of 96
```

It takes about a minute. Checked over SSH against the 20-node lab in containerlab with FRR 10.2.1, on a cloud Linux machine, not yet through OrbStack.

## Changes last until the lab is redeployed

The tool only changes the running config. To keep a change, put it in the lab's `build_lab.py`, or keep it in a file and send it again with `config -f` after each deploy.

Avoid `write memory` on the backbone labs. `configs/<node>/frr.conf` is mounted into the router, so it overwrites the file in the repo, and FRR writes `router isis` after the interfaces. In a test with FRR 8.4.1 the router then rejected its interface IS-IS settings on the next start.

## Settings

| Variable | Default | What |
|----------|---------|------|
| `CLAB_USER` | `root@clab` | `<linux user>@<OrbStack machine>`. Any user other than root needs passwordless sudo |
| `CLAB_HOST`, `CLAB_PORT` | `localhost`, `32222` | the SSH server in front of the lab host |
| `CLAB_KEY` | `~/.orbstack/ssh/id_ed25519` | private key |

## How it was checked

Run over SSH against live FRR 8.4.1 containers, wired and configured from this repo's 10-node and 20-node labs and named and labelled the way containerlab does it, plus one leaf of the EVPN lab. The test VM shell also sent the hidden prompt codes (OSC 3008) seen on the real `clab` VM. Not yet run end to end through OrbStack on a Mac or against the labs' FRR 10.2.1 image, except `glb_failover.py` (see [above](#time-a-dns-failover)).
