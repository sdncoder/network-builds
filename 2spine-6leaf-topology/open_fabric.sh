#!/bin/bash
# open_fabric.sh: vtysh into both spines and all six leaves, one tmux window,
# 8 panes in two rows:
#   top:    spine1 | spine2 | leaf1 | leaf2
#   bottom: leaf3  | leaf4  | leaf5 | leaf6
# Run inside the OrbStack VM after `containerlab deploy`. Running it again
# re-attaches to the open session.
LAB=clab-evpn-vxlan
TOP=(spine1 spine2 leaf1 leaf2)
BOTTOM=(leaf3 leaf4 leaf5 leaf6)
S=fabric
CMD=${CMD:-vtysh}       # e.g. CMD=bash ./open_fabric.sh for a shell instead

if tmux has-session -t "$S" 2>/dev/null; then
  exec tmux attach -t "$S"
fi

node_cmd() { echo "sudo docker exec -it $LAB-$1 $CMD"; }

# first pane of each row, then split each row into 4 equal panes
top=$(tmux new-session -d -s "$S" -x "$(tput cols)" -y "$(tput lines)" \
      -P -F '#{pane_id}' "$(node_cmd "${TOP[0]}")")
tmux select-pane -t "$top" -T "${TOP[0]}"
bot=$(tmux split-window -v -t "$top" -P -F '#{pane_id}' "$(node_cmd "${BOTTOM[0]}")")
tmux select-pane -t "$bot" -T "${BOTTOM[0]}"

split_row() {           # split_row <first pane> <node> <node> <node>
  local p=$1; shift
  local sizes=(75% 67% 50%)
  local i=0
  for n in "$@"; do
    p=$(tmux split-window -h -t "$p" -l "${sizes[$i]}" -P -F '#{pane_id}' "$(node_cmd "$n")")
    tmux select-pane -t "$p" -T "$n"
    i=$((i + 1))
  done
}
split_row "$top" "${TOP[@]:1}"
split_row "$bot" "${BOTTOM[@]:1}"

# node name on each pane's top border
tmux set-option -t "$S" pane-border-status top
tmux set-option -t "$S" pane-border-format ' #{pane_title} '
tmux select-pane -t "$top"
tmux attach -t "$S"
