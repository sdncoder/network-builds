#!/bin/bash
# steer.sh: move traffic at the ISP edge of the running lab, or show where it goes.
# Run it in the VM, in this folder.
#
#   ./steer.sh                          show the current state
#   ./steer.sh in N2 prepend            what N2 tells its ISP: normal, prepend, backup or none
#   ./steer.sh out N2 203.0.113.0/24    send traffic for this prefix out through N2
#   ./steer.sh reset                    back to normal
#
# Changes are made in the running config only: a redeploy also puts everything back.
set -e
EDGES="N2 N3 N18 N19" ISPS="isp1 isp2" ANYCAST=198.51.100.0/24
vty() { local n=$1 a=(); shift; for c in "$@"; do a+=(-c "$c"); done; sudo docker exec "clab-backbone20-$n" vtysh "${a[@]}"; }
conf() { local n=$1; shift; vty "$n" 'configure terminal' "$@"; }
edge() { [[ " $EDGES " == *" $1 "* ]] || { echo "Edge routers: $EDGES" >&2; exit 1; }; }
# the ISP's address and the outbound route-map in use, from the running config
out_map() { vty "$1" 'show running-config' | awk '$3 == "route-map" && $4 ~ /^ISP-OUT/ {print $2, $4; exit}'; }

inbound() {
    local isp map=ISP-OUT
    case $2 in normal) ;; prepend) map+=-PREPEND ;; backup) map+=-BACKUP ;; none) map+=-NONE ;;
        *) echo "Use normal, prepend, backup or none" >&2; exit 1 ;; esac
    read -r isp _ < <(out_map "$1")
    conf "$1" 'router bgp 65000' 'address-family ipv4 unicast' "neighbor $isp route-map $map out"
}

steered() { vty "$1" 'show running-config' | awk '/^ip prefix-list STEER-HERE.*permit/ {print $NF; exit}'; }

show() {
    printf '%-6s%-20s%s\n' EDGE 'TELLS ITS ISP' 'PULLS OUTBOUND TRAFFIC FOR'
    for n in $EDGES; do
        read -r _ map < <(out_map "$n")
        printf '%-6s%-20s%s\n' "$n" "$map" "$(steered "$n" | grep . || echo -)"
    done
    for i in $ISPS; do
        printf '\n%s, routes to %s (> is in use):\n' "$i" "$ANYCAST"
        vty "$i" 'show bgp ipv4 unicast' | awk -v p="$ANYCAST" '
            /Next Hop/ {print; next}
            /^ *[*=>sdhrRi]/ {on = (index($0, p) > 0) || (on && $2 ~ /^[0-9.]+$/ && $2 !~ /\//)}
            on && /^ *[*=>]/ {print}'
    done
}

case ${1:-show} in
    show) show ;;
    in) edge "$2"; inbound "$2" "$3"; echo "$2 now sends its ISP: $3" ;;
    out) edge "$2"; [[ -n $3 ]] || { echo "Give a prefix, for example 203.0.113.0/24" >&2; exit 1; }
         conf "$2" "ip prefix-list STEER-HERE seq 5 permit $3"; echo "Traffic for $3 now leaves at $2" ;;
    reset) for n in $EDGES; do
               inbound "$n" normal
               p=$(steered "$n"); [[ -z $p ]] || conf "$n" "no ip prefix-list STEER-HERE seq 5 permit $p"
           done; echo "All edges back to normal" ;;
    *) sed -n '2,11p' "$0"; exit 1 ;;
esac
