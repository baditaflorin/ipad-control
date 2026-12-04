#!/bin/zsh
# Install the ipad-* verbs into this Mac's aivoicebus run.d (the worker reads run.d only at start; restart it after).
# Needs: aivoicebus with a worker started with --run, and this repo (ipadctl.py) at its current path.
set -e
H=${0:A:h}; REPO=${H:h}
R=${AIVOICEBUS_RUN_D:-$HOME/.config/aivoicebus/run.d}
PY=/usr/bin/python3
DEV='[a-z0-9][a-z0-9_-]{0,30}'
URL="https?://[A-Za-z0-9._~:/?#@!\$&'()*+,;=%-]{1,500}"
TGT='[A-Za-z0-9._-]{1,60}/[A-Za-z0-9._-]{1,60}'
mkdir -p "$R"
# argv, args (regex per placeholder), sandbox, timeout
mk() { # name verb sandbox timeout regex...   (JSON built by python so quoting cannot go wrong)
  local name=$1 verb=$2 sb=$3 to=$4; shift 4
  python3 -c 'import json,sys
name,verb,sb,to,H,REPO,PY,R=sys.argv[1:9]; rx=sys.argv[9:]
argv=[PY,"-I",H+"/ipad_run.py",REPO+"/ipadctl.py",verb]+["{%d}"%i for i in range(len(rx))]
json.dump({"argv":argv,"args":rx,"sandbox":sb=="true","timeout":to},open(R+"/"+name+".json","w"))' "$name" "$verb" "$sb" "$to" "$H" "$REPO" "$PY" "$R" "$@"
  echo "wrote $R/$name.json"
}
mk ipad-devices devices true  20s
mk ipad-status  status  true  30s "$DEV"
mk ipad-text    text    true  40s "$DEV"
mk ipad-home    home    true  30s "$DEV"
mk ipad-open    open    true  60s "$DEV" "$URL"
mk ipad-shot      shot      false 60s "$DEV" "$TGT"
mk ipad-open-shot open-shot false 90s "$DEV" "$URL" "$TGT"
echo "restart the worker: launchctl kickstart -k gui/$(id -u)/org.aivoicebus.worker"
