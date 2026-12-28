#!/bin/bash
# anycast_watch: which PoP an internet user reaches, and the path there, about twice a second.
# Mounted in user1 and user2:   sudo docker exec -it clab-backbone20-user1 anycast_watch [seconds]
# PATH is traced once a second, because routers limit how often they answer a traceroute.
set -f
SECS=${1:-60} IP=198.51.100.1
declare -A NAME
while read -r ip name; do NAME[$ip]=$name; done < /etc/lab_names

trace() {   # each hop's name, e.g. "isp1 N2 pop2". A ? is a hop that did not answer
    local hop
    for hop in $(traceroute -I -n -q 1 -w 1 -m 8 "$IP" 2>/dev/null | awk 'NR > 1 {print $2}'); do
        case $hop in "$IP") hop=${pop%% *} ;; '*') hop='?' ;; esac
        printf '%s ' "${NAME[$hop]:-$hop}"
    done
}

printf '%-14s%-28s%s\n' TIME "POP THAT ANSWERS" PATH
path='' last='' traced=0 end=$((SECONDS + SECS))
while ((SECONDS < end)); do
    now=$EPOCHREALTIME
    pop=$(curl -sf -m 1 "http://$IP/") || pop='FAILED -'
    if [[ $pop == FAILED* ]]; then path=''
    elif [[ $pop != "$last" ]] || ((${now%.*} > traced)); then path=$(trace) traced=${now%.*}
    fi
    last=$pop
    printf '%-14.2f%-28s%s\n' "$now" "${pop% *}" "$path"
    sleep 0.4
done
