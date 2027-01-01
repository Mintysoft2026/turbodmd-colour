#!/bin/bash
# TurboDMD Colour start guard (runs before every start of the service).
# A newly installed version is "on trial" (/var/lib/rpi2dmd-plus/trial). The app deletes
# that file once it has run for a minute with the network up. If the service starts again
# while the trial file is still there, the new version failed: go back to the previous one.
STATE=/var/lib/rpi2dmd-plus
ROOT=/opt/rpi2dmd-plus
TRIAL=$STATE/trial
LOG=$STATE/events.log
UNIT=/etc/systemd/system/rpi2dmd-plus.service
[ -f "$TRIAL" ] || exit 0
get() { sed -n "s/^$1=//p" "$TRIAL" | head -1; }
version=$(get version); previous=$(get previous); starts=$(get starts)
starts=$(( ${starts:-0} + 1 ))
if [ "$starts" -ge 2 ] && [ -n "$previous" ] && [ -d "$ROOT/versions/$previous" ]; then
  # an earlier version knows nothing of PLEASE WAIT on the panel: stop it first
  touch /run/rpi2dmd-panel-taken 2>/dev/null
  systemctl stop rpi2dmd-plus-wait.service 2>/dev/null
  ln -sfn "versions/$previous" "$ROOT/current.new" && mv -Tf "$ROOT/current.new" "$ROOT/current"
  [ -f "$ROOT/versions/$previous/deploy/guard.sh" ] && cp "$ROOT/versions/$previous/deploy/guard.sh" "$ROOT/guard.sh"
  # the earlier version's own service file too. It counts from the next start; an earlier version expects the
  # network to be there, so wait for that now, at most a minute
  U=$ROOT/versions/$previous/deploy/rpi2dmd-plus.service
  if [ -f "$U" ] && [ -f "$UNIT" ] && ! cmp -s "$U" "$UNIT"; then
    cp "$U" "$UNIT.new" && mv -f "$UNIT.new" "$UNIT"
    for _ in $(seq 60); do
      systemctl show --property=Job basic.target network.target time-sync.target 2>/dev/null | grep -q '^Job=[1-9]' || break
      sleep 1
    done
  fi
  rm -f "$TRIAL"
  # don't let automatic updates bring the failed version straight back, and put the settings
  # back as they were before the failed version first read them (it keeps a copy, from 2.6.0)
  python3 - "$STATE/settings.json" "$version" <<'PY' 2>/dev/null || true
import json, sys
p, v = sys.argv[1], sys.argv[2]
try:
    d = json.load(open(p))
except Exception:
    d = {}
try:
    old = json.load(open(p[:-5] + ".before-" + v + ".json"))
    if isinstance(old, dict):
        for k in ("admin_user", "admin_password", "hostname", "timezone"):
            if k in d:
                old[k] = d[k]
        d = old
except Exception:
    pass
d["skip_version"] = v
json.dump(d, open(p, "w"), indent=1, sort_keys=True)
PY
  echo "$(date '+%F %T') Version $version restarted before it was confirmed: went back to $previous" >> "$LOG"
  exit 0
fi
sed -i "s/^starts=.*/starts=$starts/" "$TRIAL"
exit 0
