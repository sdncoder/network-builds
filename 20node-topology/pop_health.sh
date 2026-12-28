#!/bin/sh
# pop_health: withdraw this PoP's anycast prefix when its server stops answering. Runs on N2
# and N18, started by containerlab:   pop_health <server> <prefix>
#
# While the server answers OK, the router has a static route for the prefix and announces it
# in BGP. After 3 failed checks in a row this script removes the static route: BGP stops
# announcing the prefix, and this router follows the other PoP's route like everyone else.
# After 3 good checks it puts the route back. It acts only when the health changes, so a route
# you remove by hand stays out until then. Messages: sudo docker exec clab-backbone20-N2 cat /tmp/pop_health.log
SERVER=$1 PREFIX=$2 TRIES=3
state=up n=0

while sleep 1; do
    if [ "$(wget -q -T 1 -O - "http://$SERVER/health" 2>/dev/null)" = OK ]; then now=up; else now=down; fi
    if [ $now = $state ]; then n=0; continue; fi
    n=$((n + 1))
    [ $n -lt $TRIES ] && continue
    no=''; [ $now = down ] && no='no '
    # if FRR is not ready yet, try again on the next check
    vtysh -c 'configure terminal' -c "${no}ip route $PREFIX $SERVER" >/dev/null 2>&1 || continue
    state=$now n=0
    echo "$(date +%T) pop_health: $SERVER is $now, ${no}ip route $PREFIX $SERVER"
done
