#!/bin/bash
# glb_watch: show DNS steering from a client, about twice a second. Mounted in client2 and
# client18:   sudo docker exec -it clab-backbone20-client2 glb_watch [seconds] [name]
#
# DNS columns: what each DNS server answers right now.
# WEB column:  what a user sees. Like a browser, it keeps a DNS answer until its TTL
#              runs out, then asks again, so it shows how long clients stay on a dead site.
SECS=${1:-60} NAME=${2:-app.lab}
mapfile -t SERVERS < <(awk '$1 == "nameserver" {print $2}' /etc/resolv.conf)

answer() { dig +noall +answer +time=1 +tries=1 "@$1" "$NAME" A | awk '$4 == "A" {print $2, $5; exit}'; }

printf '%-14s' TIME; printf '%-16s' "${SERVERS[@]/#/@}"; echo WEB
ip='' expires=0 end=$((SECONDS + SECS))
while ((SECONDS < end)); do
    now=$EPOCHREALTIME
    line=''
    for s in "${SERVERS[@]}"; do
        read -r ttl a < <(answer "$s")
        line+=$(printf '%-16s' "${a:--}")
        # the user's own lookup: the first server that answers, once the TTL has run out
        if [[ -n $a ]] && ((${now%.*} >= expires)); then ip=$a expires=$((${now%.*} + ttl)); fi
    done
    web=$(curl -sf -m 1 --resolve "$NAME:80:${ip:-0.0.0.0}" "http://$NAME/") || web="FAILED ${ip:--}"
    printf '%-14.2f%s%s\n' "$now" "$line" "$web"
    sleep 0.4
done
