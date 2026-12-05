# ipad-control

Drive a physical iPad (tested: iPad 5th gen, iPadOS 16.7) from a Mac, as a Python library, a CLI and a stdio **MCP server**,
so any agent (Claude Code, Codex, ...) can tap, type, scroll, take screenshots and launch apps on a real device.

It is a thin layer over [WebDriverAgent](https://github.com/appium/WebDriverAgent) (Appium's fork) reached over USB with
`iproxy`. Standard library only; no packages to install besides the Mac tools below.

| file | what |
|---|---|
| `start-wda.sh` | clones + signs WebDriverAgent, opens the USB tunnel (`127.0.0.1:8100`), runs the runner. Keep it running. |
| `ipadctl.py` | library + CLI + MCP server (stdio and HTTP), 28 tools. `python3 ipadctl.py --help` |
| `aivoicebus/` | fixed `ipad-*` verbs for [aivoicebus](https://github.com/baditaflorin/aivoicebus) `run` (open a link on a device, text, screenshot sent back as a file) |

## Requirements
- macOS with full Xcode (matching your macOS), a USB cable, the iPad trusted and **Developer Mode on**
  (Settings > Privacy & Security; the switch appears after Xcode has seen the device).
- `brew install libimobiledevice ideviceinstaller libusbmuxd` (gives `idevice_id`, `iproxy`, `ideviceinstaller`).
- An Apple ID added in Xcode > Settings > Accounts (a free one works; the signature then lasts 7 days, re-run `start-wda.sh`).
- On the iPad: Settings > Developer > Enable UI Automation; after the first install, trust the developer profile in
  Settings > General > VPN & Device Management; Auto-Lock to Never.

## Setup
```
mkdir -p ~/.config/ipad-control && cat > ~/.config/ipad-control/env <<'EOF'
IPAD_TEAM_ID=XXXXXXXXXX            # your Apple developer team id
IPAD_BUNDLE_PREFIX=org.yourname.wda  # unique: the stock com.facebook ids are taken on free accounts
# IPAD_UDID=...                    # optional, default: first device from idevice_id -l
EOF
chmod 600 ~/.config/ipad-control/env
./start-wda.sh        # first run clones WebDriverAgent at a pinned commit; watch build.log / run.log
python3 ipadctl.py status
```

## Use
CLI, every command prints JSON:
```
python3 ipadctl.py up                      # start tunnel + WDA if they are down
python3 ipadctl.py screen_text             # visible labels (cheap), then
python3 ipadctl.py tap_text "General"
python3 ipadctl.py screenshot out=/tmp/a.png max_width=800
python3 ipadctl.py launch com.apple.mobilesafari
python3 ipadctl.py open_url https://example.com
```
MCP on the same Mac:
```
claude mcp add --scope user ipad -- python3 /path/to/ipad-control/ipadctl.py mcp
# Codex, ~/.codex/config.toml:
# [mcp_servers.ipad]
# command = "python3"
# args = ["/path/to/ipad-control/ipadctl.py", "mcp"]
```
MCP from another machine: stdio over ssh, nothing is exposed on the network:
`command: ssh   args: [<mac-ssh-host>, python3, /path/to/ipad-control/ipadctl.py, mcp]`

Coordinates are points in the current orientation (portrait iPad = 768x1024; screenshots are 2x pixels).

## Several devices (iPads, iPhones)
List them in `~/.config/ipad-control/devices.json` (private, never commit it). One USB tunnel port per device, WebDriverAgent stays on 8100 inside each:
```
{"default": "ipad1", "devices": {
  "ipad1":  {"udid": "<udid>", "port": 8100, "kind": "ipad",   "note": "front desk"},
  "iphone1": {"udid": "<udid>", "port": 8101, "kind": "iphone", "note": "spare"}}}
```
`IPAD_UDID=<udid> IPAD_PORT=8101 IPAD_NAME=iphone1 ./start-wda.sh` starts one device (own `dd-iphone1/` and logs); `ipadctl.py up` does it for you.
`ipadctl.py devices` shows every device and whether its WebDriverAgent answers; every tool takes `device` (`ipadctl.py --device iphone1 screen_text`).
With no `devices.json` there is one device, `default`, exactly as before. Several devices need one cable each and one signing identity (7-day free signature per device).

## MCP over HTTP (other machines, no ssh)
```
python3 ipadctl.py serve                 # binds the Tailscale IPv4 (or 127.0.0.1 without a tailnet); --bind/--port to choose
```
`POST /mcp` with JSON-RPC and `Authorization: Bearer <token>`; `GET /healthz` answers `{"ok":true}` without a token. The token is
generated on first start into `~/.config/ipad-control/token` (mode 600, never printed; or set `IPAD_TOKEN`/`IPAD_TOKEN_FILE`).
It refuses `0.0.0.0`/`::`. Do not publish the port beyond the tailnet, and restrict it in the tailnet policy to the machines that need it.
WebDriverAgent itself stays on `127.0.0.1`: only the 28 tools are reachable, not a shell and not raw WDA.
Keep it running with launchd: `org.ipadctl.serve.plist.example` (replace `__HOME__`, copy to `~/Library/LaunchAgents/`, `launchctl bootstrap gui/$(id -u) ...`);
`--wait-tailnet 300` makes it wait for Tailscale at login instead of falling back to loopback.
On another Mac (needs a tailnet grant to `tcp:8765`): `client/register-remote.sh [name] [url]` reads its config from `~/.config/ipad-control/remote.env` (`IPAD_REMOTE_URL`, `IPAD_REMOTE_TOKEN_CMD`)
, fetches the token with that command and runs `claude mcp add --transport http ...`.

## aivoicebus (no MCP needed)
`aivoicebus/install.sh` writes `run.d/ipad-*.json` for the aivoicebus worker (restart the worker afterwards). Then from any allowed machine:
```
aivoicebus run MAC -- ipad-devices
aivoicebus run MAC -- ipad-text ipad1                       # what is on screen, as text
aivoicebus run MAC -- ipad-open ipad1 https://example.com   # open a link on the device
aivoicebus run MAC -- ipad-open-shot ipad1 https://example.com me-host/claude.ab12   # open, wait, send the screenshot as a file to that session
```
Fixed verbs only (devices, status, text, home, open, shot, open-shot): nothing types, taps or answers a dialog. `text` and screenshots show
whatever is on the screen, including personal widgets: keep the worker's allowed senders to your own machines.

## Rules for agents
- Never enter the passcode, an Apple ID password or payment details: stop and ask the person.
- There is deliberately **no `lock` tool**: with a passcode set, a locked screen stays locked until a human types the code.
- Permission dialogs (location, camera, notifications) are the person's call: `alert text` shows it, ask first.
- Prefer `screen_text` + `tap_text` to coordinates; use a screenshot when layout matters.

## Starting WebDriverAgent may need a human (iPad with a passcode)
Observed: with **Settings > Developer > Enable UI Automation** off, every runner start shows **"Touch ID for XCTest - Enable UI Automation"**
on the iPad and waits for a fingerprint or the passcode; unanswered it fails with `Timed out while enabling automation mode`.
After switching that setting on, the next start showed no prompt (one observation, not a guarantee).
Either way: start WDA once, **keep it running**, and treat an iPad/Mac reboot, an unplugged cable or a signature renewal as
events that might need a person at the iPad. `start-wda.sh` retries a few times and then gives up.

## Known limits
- Safari page content (links, headings, paragraphs) **is** in the accessibility tree on iOS 16 once the page has loaded (verified on example.com / iana.org: `screen_text` and `tap_text` on a page link work); canvas/image-only content still needs a screenshot.
- `clipboard_get` returns empty after `clipboard_set` on iOS 16; treat it as unreliable.
- `devicectl` does not see iOS 16: use `idevice*` tools / `xcodebuild -destination id=<udid>` (what this repo does).
- A free Apple ID signature expires after 7 days.
- **Security:** WebDriverAgent listens on the iPad's Wi-Fi address, port 8100, **without authentication**: anyone on the same
  network can drive the device. Use it on trusted networks only and never forward 8100 beyond localhost.
- A device managed by an organisation (MDM) can have profiles, apps or Developer Mode removed at any time.

## License
MIT. WebDriverAgent is BSD-licensed and is cloned, not redistributed.
