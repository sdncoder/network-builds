# network-builds

Lab builds for the backbone network models, run with containerlab and FRR on a Mac.

## Builds

| Build | Description |
|-------|-------------|
| [10node-backbone-frr](10node-backbone-frr/) | 10 FRR routers, 17 links (3+ per node), IS-IS L2 and iBGP with route reflectors |
| [20node-topology](20node-topology/) | 20 FRR routers on the 20-node, 4-DC model (DCs N1, N4, N16, N20), 34 x 100G links, IS-IS L2 with route-km metrics and iBGP with route reflectors, plus DNS steering (GLB) between web servers at N4 and N16, and an internet edge with two external ISP routers (eBGP, BFD, anycast). Optional [Prometheus and Grafana monitoring](20node-topology/monitoring/) |
| [2spine-6leaf-topology](2spine-6leaf-topology/) | 2 spines, 6 leaves (12 x 100G), 12 hosts: FRR BGP EVPN over VXLAN, eBGP underlay, L2 VNIs 10010/10020 and L3 VNI 50001 with anycast gateway |

## Tools

| Tool | Description |
|------|-------------|
| [netmiko-tools](netmiko-tools/) | Read and change the routers of any running lab from Python on the Mac, with Netmiko |

## Orb setup

Lab host: an Ubuntu VM in OrbStack on the Mac, running Docker, containerlab and the FRR router image.

| Step | What | Status |
|------|------|--------|
| 1 | Install OrbStack | Done |
| 2 | Create the Linux VM | Done |
| 3 | Install Docker and containerlab | Done |
| 4 | Pull the FRR image | Done |

### Step 1: Install OrbStack (on the Mac)

```bash
brew install --cask orbstack
open -a OrbStack          # finish the first-run prompts
```

In OrbStack's Settings, set the memory limit to about 8 GB.

### Step 2: Create the Linux VM and open a shell

```bash
orb create ubuntu clab
orb -m clab               # you are now inside Ubuntu
```

### Step 3: Install Docker and containerlab (inside the VM)

```bash
curl -sL https://containerlab.dev/setup | sudo -E bash -s "all"
containerlab version
```

### Step 4: Pull the FRR image

```bash
sudo docker pull quay.io/frrouting/frr:10.2.1
sudo docker image inspect quay.io/frrouting/frr:10.2.1 -f '{{.Architecture}}'   # should print arm64 on Apple Silicon
```
