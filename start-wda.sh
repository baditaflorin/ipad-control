#!/bin/zsh
# Build/sign WebDriverAgent for the USB-connected iPad, open the tunnel (127.0.0.1:8100) and run the runner.
# Config (env or ~/.config/ipad-control/env):
#   IPAD_TEAM_ID        Apple developer team id (required; Xcode > Settings > Accounts must hold the Apple ID)
#   IPAD_UDID           device id (default: first device from `idevice_id -l`)
#   IPAD_BUNDLE_PREFIX  unique reverse-DNS prefix, e.g. org.yourname.wda (the stock com.facebook ids are taken)
#   IPAD_HOME           where WebDriverAgent/, dd/ and logs live (default: this script's folder)
#   IPAD_PORT           local tunnel port (default 8100; one per device when several are plugged in)
#   IPAD_NAME           device name from devices.json: gives that device its own dd-NAME/ and logs (default: none)
set -e
export DEVELOPER_DIR=${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}
CONF=${IPAD_CONF:-$HOME/.config/ipad-control/env}
[ -f "$CONF" ] && source "$CONF"
D=${IPAD_HOME:-${0:A:h}}
PORT=${IPAD_PORT:-8100}
SFX=${IPAD_NAME:+-$IPAD_NAME}   # per-device derived data and logs, so several devices do not clobber each other
UDID=${IPAD_UDID:-$(idevice_id -l | head -1)}
TEAM=${IPAD_TEAM_ID:?set IPAD_TEAM_ID (see header)}
PREFIX=${IPAD_BUNDLE_PREFIX:?set IPAD_BUNDLE_PREFIX (see header)}
WDA_REF=30aac069ecf7891fe1673482d3e962b181e714b5   # appium/WebDriverAgent commit this was tested with
[ -n "$UDID" ] || { echo "no iOS device found over USB" >&2; exit 1; }

if [ ! -d "$D/WebDriverAgent" ]; then
  git clone https://github.com/appium/WebDriverAgent.git "$D/WebDriverAgent"
  git -C "$D/WebDriverAgent" checkout --quiet "$WDA_REF"
  sed -i '' -e "s/com\.facebook\.WebDriverAgentRunner/$PREFIX.runner/g" \
            -e "s/com\.facebook\.WebDriverAgentLib/$PREFIX.lib/g" "$D/WebDriverAgent/WebDriverAgent.xcodeproj/project.pbxproj"
fi

pkill -f "iproxy.* $PORT:8100" 2>/dev/null || true
cd "$D/WebDriverAgent"
ARGS=(-project WebDriverAgent.xcodeproj -scheme WebDriverAgentRunner -destination "id=$UDID" -derivedDataPath "$D/dd$SFX"
      -allowProvisioningUpdates DEVELOPMENT_TEAM=$TEAM)
xcodebuild "${ARGS[@]}" -allowProvisioningDeviceRegistration CODE_SIGN_STYLE=Automatic build-for-testing > "$D/build$SFX.log" 2>&1
nohup iproxy -u "$UDID" $PORT:8100 > "$D/iproxy$SFX.log" 2>&1 &
# The runner never ends by itself. If it dies (the first start often fails with "Timed out while enabling
# automation mode"; a retry works), restart it; give up after 5 quick failures in a row.
fails=0
while [ $fails -lt 5 ]; do
  start=$SECONDS
  xcodebuild "${ARGS[@]}" test-without-building > "$D/run$SFX.log" 2>&1 || true
  if [ $((SECONDS - start)) -lt 90 ]; then fails=$((fails + 1)); else fails=0; fi
  sleep 8
done
echo "WDA runner failed $fails times in a row; see $D/run$SFX.log" >&2
exit 1
