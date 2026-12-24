# netmiko-tools

Read and change the FRR routers of a running containerlab lab from Python on the Mac, using [Netmiko](https://github.com/ktbyers/netmiko). Works with all three labs in this repo, with no change to the labs.

The routers have no SSH server, so Netmiko logs in to the OrbStack VM and opens the router's shell from there:

```
Mac  --SSH, localhost:32222-->  OrbStack VM "clab"  --docker exec-->  vtysh on the router
```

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

Run over SSH against live FRR 8.4.1 containers, wired and configured from this repo's 10-node and 20-node labs and named and labelled the way containerlab does it, plus one leaf of the EVPN lab. The test VM shell also sent the hidden prompt codes (OSC 3008) seen on the real `clab` VM. Not yet run end to end through OrbStack on a Mac or against the labs' FRR 10.2.1 image.
