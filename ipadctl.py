#!/usr/bin/env python3
"""ipadctl - drive the iPad (WebDriverAgent over USB) as a library, a CLI and a stdio MCP server.

Needs only the Python 3 standard library plus the tools already on this Mac
(iproxy, ideviceinstaller, sips). WebDriverAgent must be running: `ipadctl up`.

CLI    : ipadctl.py <command> [args]      (every command prints JSON; --help lists them)
MCP    : ipadctl.py mcp                   (stdio server; register as a command in any MCP client)
Remote : ssh <this-mac> python3 ~/ipad-control/ipadctl.py mcp   (stdio over ssh, nothing is exposed)
Coordinates are POINTS in the current orientation (portrait iPad = 768x1024; screenshots are 2x pixels).
"""
import base64, json, os, re, subprocess, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("IPAD_WDA_URL", "http://127.0.0.1:8100")
UDID = os.environ.get("IPAD_UDID") or subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split("\n")[0].strip()
SHOT_DIR = os.environ.get("IPAD_SHOT_DIR", os.path.join(HERE, "shots"))
TEXT_TYPES = ("StaticText", "Button", "Link", "TextField", "SecureTextField", "TextView", "Switch", "Cell",
              "SearchField", "Image", "Other", "Window", "NavigationBar", "Alert", "TabBar", "Tab", "Toggle")


class IpadError(Exception):
    pass


# ---------------------------------------------------------------- transport
def _http(method, path, body=None, timeout=60):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("value", {}).get("message", "")
        except Exception:
            msg = ""
        raise IpadError(f"WDA {e.code} on {path}: {msg[:300]}")
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        raise IpadError(f"cannot reach WebDriverAgent at {BASE} ({e}). Run: ipadctl.py up")


def wda_up():
    try:
        _http("GET", "/status", timeout=5)
        return True
    except IpadError:
        return False


_sid = None


def sid():
    global _sid
    if _sid:
        return _sid
    s = _http("GET", "/status").get("sessionId")
    if not s:
        r = _http("POST", "/session", {"capabilities": {}})
        s = r.get("sessionId") or r["value"]["sessionId"]
    _sid = s
    return s


def S(method, path, body=None, timeout=60):
    """Session call; recreates the session once if it went stale."""
    global _sid
    try:
        return _http(method, f"/session/{sid()}{path}", body, timeout).get("value")
    except IpadError as e:
        if "invalid session" in str(e).lower() or "404" in str(e) and "session" in str(e).lower():
            _sid = None
            return _http(method, f"/session/{sid()}{path}", body, timeout).get("value")
        raise


# ---------------------------------------------------------------- geometry / ui tree
def _frame(s):
    m = re.findall(r"-?\d+(?:\.\d+)?", s or "")
    if len(m) != 4:
        return None
    x, y, w, h = map(float, m)
    return x, y, w, h


def ui_items(max_items=400):
    """Visible UI elements with text, from ONE /source call (fast). Each: type,label,value,x,y,w,h,cx,cy."""
    tree = S("GET", "/source?format=json", timeout=120)
    out = []

    def walk(n):
        if len(out) >= max_items:
            return
        t = n.get("type", "")
        label, value = n.get("label"), n.get("value")
        fr = _frame(n.get("frame"))
        text = label or (value if isinstance(value, str) else None)
        if text is not None and not text.strip(" ,.‎‏"):
            text = None
        if text and fr and n.get("isVisible") in ("1", True) and t in TEXT_TYPES and fr[2] > 0 and fr[3] > 0:
            x, y, w, h = fr
            out.append({"type": t, "label": label, "value": value if value != label else None,
                        "x": round(x), "y": round(y), "w": round(w), "h": round(h),
                        "cx": round(x + w / 2), "cy": round(y + h / 2),
                        "enabled": n.get("isEnabled") in ("1", True)})
        for c in n.get("children") or []:
            walk(c)

    walk(tree)
    return out


def _find(text, exact=False, index=0):
    items = ui_items()
    low = text.lower()
    hits = [i for i in items if any(isinstance(v, str) and ((v == text) if exact else (low in v.lower()))
                                    for v in (i["label"], i["value"]))]
    if not hits:
        raise IpadError(f"no visible element containing {text!r} (try screen_text)")
    # prefer interactive element types over containers
    hits.sort(key=lambda i: (i["type"] in ("Other", "Window", "Cell"), i["w"] * i["h"]))
    return hits[index] if index < len(hits) else hits[0]


# ---------------------------------------------------------------- primitives
def up(wait=90):
    """Make sure the tunnel and WebDriverAgent are running (starts start-wda.sh in the background if not)."""
    if wda_up():
        return {"wda": "already running"}
    subprocess.Popen(["/bin/zsh", os.path.join(HERE, "start-wda.sh")], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.time() + wait
    while time.time() < end:
        time.sleep(3)
        if wda_up():
            return {"wda": "started"}
    raise IpadError("WDA did not come up in time: iPad unplugged/locked, Trust/Developer Mode lost, or signing expired "
                    "(see run.log and build.log next to start-wda.sh)")


def status():
    st = _http("GET", "/status", timeout=10)["value"]
    dev = _http("GET", "/wda/device/info", timeout=10)["value"]
    bat = S("GET", "/wda/batteryInfo")
    return {"ios": st.get("os", {}).get("version"), "name": dev.get("name"), "model": dev.get("model"),
            "orientation": S("GET", "/orientation"), "window": S("GET", "/window/size"),
            "battery_pct": round(bat["level"] * 100), "charging": bat["state"] in (2, 3),
            "locked": _http("GET", "/wda/locked").get("value"), "thermal": dev.get("thermalState"),
            "active_app": active_app().get("bundleId"), "timezone": dev.get("timeZone")}


def screenshot(out=None, max_width=1024):
    os.makedirs(SHOT_DIR, exist_ok=True)
    out = out or os.path.join(SHOT_DIR, time.strftime("shot-%Y%m%d-%H%M%S.png"))
    open(out, "wb").write(base64.b64decode(_http("GET", "/screenshot", timeout=60)["value"]))
    if max_width:
        subprocess.run(["sips", "--resampleWidth", str(max_width), out], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    return out


def screen_text(max_items=200):
    return [{k: v for k, v in i.items() if k not in ("x", "y", "w", "h", "enabled") and v is not None}
            for i in ui_items(max_items)]


def tap(x, y):
    S("POST", "/wda/tap", {"x": float(x), "y": float(y)}); return {"tapped": [x, y]}


def double_tap(x, y):
    S("POST", "/wda/doubleTap", {"x": float(x), "y": float(y)}); return {"double_tapped": [x, y]}


def long_press(x, y, seconds=1.0):
    S("POST", "/wda/touchAndHold", {"x": float(x), "y": float(y), "duration": float(seconds)})
    return {"long_pressed": [x, y], "seconds": seconds}


def tap_text(text, exact=False, index=0):
    i = _find(text, exact, index); tap(i["cx"], i["cy"])
    return {"tapped": i["label"] or i["value"], "type": i["type"], "at": [i["cx"], i["cy"]]}


def swipe(x1, y1, x2, y2, seconds=0.3):
    S("POST", "/wda/dragfromtoforduration", {"fromX": float(x1), "fromY": float(y1), "toX": float(x2),
                                              "toY": float(y2), "duration": float(seconds)})
    return {"swiped": [x1, y1, x2, y2]}


def scroll(direction="down", amount=0.6):
    """Scroll the content like a finger: direction is where you want to GO (down = see content further down)."""
    w = S("GET", "/window/size"); W, H = w["width"], w["height"]
    cx, cy, d = W / 2, H / 2, H * amount / 2
    a, b = {"down": (cy + d, cy - d), "up": (cy - d, cy + d)}.get(direction, (None, None))
    if a is not None:
        return swipe(cx, a, cx, b)
    d = W * amount / 2
    a, b = {"right": (cx + d, cx - d), "left": (cx - d, cx + d)}[direction]
    return swipe(a, cy, b, cy)


def type_text(text, clear_first=False):
    """Types into the focused field (tap it first). \\n presses Return."""
    if clear_first:
        S("POST", "/wda/keys", {"value": ["\b"] * 80})
    S("POST", "/wda/keys", {"value": list(text)}); return {"typed": len(text)}


def button(name):
    """name: home | volumeUp | volumeDown"""
    S("POST", "/wda/pressButton", {"name": name}); return {"pressed": name}


def home():
    _http("POST", "/wda/homescreen"); return {"home": True}


def lock():
    _http("POST", "/wda/lock"); return {"locked": True}


def unlock():
    try:
        _http("POST", "/wda/unlock", timeout=30)
    except IpadError:
        pass
    locked = _http("GET", "/wda/locked").get("value")
    if locked:
        raise IpadError("iPad is locked and needs its passcode. Do NOT try to enter it: ask the user to unlock it "
                        "(and to set Settings > Display & Brightness > Auto-Lock to Never).")
    return {"locked": False}


def launch(bundle_id):
    S("POST", "/wda/apps/launch", {"bundleId": bundle_id}); return {"launched": bundle_id}


def activate(bundle_id):
    S("POST", "/wda/apps/activate", {"bundleId": bundle_id}); return {"activated": bundle_id}


def terminate(bundle_id):
    return {"terminated": S("POST", "/wda/apps/terminate", {"bundleId": bundle_id}), "bundle": bundle_id}


def active_app():
    return S("GET", "/wda/activeAppInfo") or {}


def open_url(url):
    """Opens a URL in Safari (waits for load roughly)."""
    S("POST", "/url", {"url": url}); time.sleep(3); return {"opened": url}


def rotate(orientation):
    S("POST", "/orientation", {"orientation": orientation.upper()}); return {"orientation": orientation.upper()}


def clipboard_get():
    v = S("POST", "/wda/getPasteboard", {"contentType": "plaintext"})
    return {"text": base64.b64decode(v).decode("utf-8", "replace") if v else ""}


def clipboard_set(text):
    S("POST", "/wda/setPasteboard", {"content": base64.b64encode(text.encode()).decode(), "contentType": "plaintext"})
    return {"set": len(text)}


def alert(action="text"):
    """action: text | accept | dismiss (system dialogs such as permission prompts)"""
    try:
        if action == "text":
            return {"alert": S("GET", "/alert/text")}
        S("POST", f"/alert/{action}"); return {"alert": action}
    except IpadError as e:
        return {"alert": None, "note": str(e)[:120]}


def wait_for_text(text, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            return {"found": True, "element": _find(text)}
        except IpadError:
            time.sleep(1.5)
    return {"found": False}


def installed_apps():
    r = subprocess.run(["ideviceinstaller", "-u", UDID, "list", "--all"], capture_output=True, text=True, timeout=60)
    rows = [l.split(", ") for l in r.stdout.splitlines()[1:] if l.strip()]
    return [{"bundle_id": a[0], "name": a[2].strip('"') if len(a) > 2 else ""} for a in rows]


def install_ipa(path):
    r = subprocess.run(["ideviceinstaller", "-u", UDID, "install", path], capture_output=True, text=True, timeout=300)
    return {"ok": r.returncode == 0, "output": (r.stdout + r.stderr)[-400:]}


def uninstall(bundle_id):
    r = subprocess.run(["ideviceinstaller", "-u", UDID, "uninstall", bundle_id], capture_output=True, text=True, timeout=120)
    return {"ok": r.returncode == 0, "output": (r.stdout + r.stderr)[-300:]}


# ---------------------------------------------------------------- tool table (CLI + MCP share it)
P = lambda **k: {"type": "object", "properties": k, "required": [n for n, v in k.items() if v.pop("_req", False)]}
N = lambda d, **x: {"type": "number", "description": d, **x}
T = lambda d, **x: {"type": "string", "description": d, **x}
B = lambda d, **x: {"type": "boolean", "description": d, **x}

TOOLS = {
    "status": (status, "Device state: iOS, battery, orientation, locked, active app.", P()),
    "up": (up, "Start the tunnel + WebDriverAgent if they are not running.", P()),
    "screenshot": (screenshot, "Screenshot of the iPad (returned as an image over MCP; file path in CLI).",
                   P(out=T("output file path (CLI)"), max_width=N("pixel width, default 1024"))),
    "screen_text": (screen_text, "All visible text/labels on screen (cheap alternative to a screenshot).", P()),
    "tap": (tap, "Tap at x,y in points.", P(x=N("x", _req=True), y=N("y", _req=True))),
    "tap_text": (tap_text, "Tap the visible element whose label contains text (best way to press buttons/links).",
                 P(text=T("label to find", _req=True), exact=B("exact match"), index=N("nth match, default 0"))),
    "double_tap": (double_tap, "Double tap at x,y.", P(x=N("x", _req=True), y=N("y", _req=True))),
    "long_press": (long_press, "Press and hold at x,y.", P(x=N("x", _req=True), y=N("y", _req=True), seconds=N("duration"))),
    "swipe": (swipe, "Swipe from (x1,y1) to (x2,y2).",
              P(x1=N("x1", _req=True), y1=N("y1", _req=True), x2=N("x2", _req=True), y2=N("y2", _req=True), seconds=N("duration"))),
    "scroll": (scroll, "Scroll the screen content.", P(direction=T("down|up|left|right", enum=["down", "up", "left", "right"]), amount=N("fraction of screen, default 0.6"))),
    "type_text": (type_text, "Type into the focused field (tap it first). Use \\n for Return.", P(text=T("text", _req=True), clear_first=B("delete existing text first"))),
    "button": (button, "Hardware button.", P(name=T("home|volumeUp|volumeDown", enum=["home", "volumeUp", "volumeDown"], _req=True))),
    "home": (home, "Go to the home screen.", P()),
    # NOTE: no `lock` tool on purpose. This iPad has a passcode that agents must never enter; once locked it
    # stays locked until the user types the code (learned the hard way 2026-12-03).
    "unlock": (unlock, "Try to wake/unlock the screen. Fails if a passcode is set: then STOP and ask the user.", P()),
    "launch": (launch, "Launch an app by bundle id (e.g. com.apple.mobilesafari, com.apple.Preferences, com.apple.camera).", P(bundle_id=T("bundle id", _req=True))),
    "activate": (activate, "Bring a running app to the front.", P(bundle_id=T("bundle id", _req=True))),
    "terminate": (terminate, "Quit an app.", P(bundle_id=T("bundle id", _req=True))),
    "active_app": (active_app, "Which app is in the foreground.", P()),
    "open_url": (open_url, "Open a URL in Safari.", P(url=T("https URL", _req=True))),
    "rotate": (rotate, "Set orientation.", P(orientation=T("PORTRAIT|LANDSCAPE", enum=["PORTRAIT", "LANDSCAPE"], _req=True))),
    "clipboard_get": (clipboard_get, "Read the iPad clipboard (an app must be in the foreground).", P()),
    "clipboard_set": (clipboard_set, "Set the iPad clipboard.", P(text=T("text", _req=True))),
    "alert": (alert, "Read or answer a system dialog (permission prompt etc.).", P(action=T("text|accept|dismiss", enum=["text", "accept", "dismiss"]))),
    "wait_for_text": (wait_for_text, "Wait until text is visible.", P(text=T("text", _req=True), timeout=N("seconds, default 20"))),
    "installed_apps": (installed_apps, "List installed apps.", P()),
    "install_ipa": (install_ipa, "Install a signed .ipa from this Mac's disk.", P(path=T("absolute path", _req=True))),
    "uninstall": (uninstall, "Uninstall an app by bundle id.", P(bundle_id=T("bundle id", _req=True))),
}


def call_tool(name, args):
    fn = TOOLS[name][0]
    import inspect
    ok = inspect.signature(fn).parameters
    return fn(**{k: v for k, v in (args or {}).items() if k in ok})


# ---------------------------------------------------------------- MCP stdio server
def mcp_serve():
    def send(o):
        sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        mid, meth = m.get("id"), m.get("method", "")
        if mid is None:
            continue  # notification
        if meth == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": (m.get("params") or {}).get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "ipadctl", "version": "0.1.0"},
                "instructions": "Controls one physical iPad (iPadOS 16) through WebDriverAgent. Prefer screen_text and tap_text "
                                "over coordinates; take a screenshot when layout matters. Never enter passwords or approve "
                                "permission/payment dialogs without the user's say-so. If the screen shows 'Enter Passcode', stop and ask the user."}})
        elif meth == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [
                {"name": n, "description": d, "inputSchema": sch} for n, (_, d, sch) in TOOLS.items()]}})
        elif meth == "tools/call":
            p = m.get("params") or {}
            name, args = p.get("name"), p.get("arguments") or {}
            try:
                if name not in TOOLS:
                    raise IpadError(f"unknown tool {name}")
                res = call_tool(name, args)
                if name == "screenshot":
                    path = res
                    content = [{"type": "image", "data": base64.b64encode(open(path, "rb").read()).decode(), "mimeType": "image/png"},
                               {"type": "text", "text": json.dumps({"file": path})}]
                else:
                    content = [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": content}})
            except Exception as e:
                send({"jsonrpc": "2.0", "id": mid, "result": {"isError": True, "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}]}})
        elif meth == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {meth}"}})


# ---------------------------------------------------------------- CLI
def cli(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__ + "\nCommands:")
        for n, (_, d, sch) in TOOLS.items():
            print(f"  {n:15} {' '.join(sch['properties'])}  - {d}")
        return 0
    if argv[0] == "mcp":
        mcp_serve(); return 0
    name, rest = argv[0], argv[1:]
    if name not in TOOLS:
        print(json.dumps({"error": f"unknown command {name}"})); return 2
    schema = TOOLS[name][2]["properties"]
    pos = [r for r in rest if "=" not in r or r.split("=", 1)[0] not in schema]
    named = dict(r.split("=", 1) for r in rest if "=" in r and r.split("=", 1)[0] in schema)
    named.update(dict(zip([p for p in schema if p not in named], pos)))
    args = {}
    for k, v in named.items():
        t = schema[k]["type"]
        args[k] = float(v) if t == "number" else (v.lower() in ("1", "true", "yes") if t == "boolean" else v)
    try:
        print(json.dumps(call_tool(name, args), ensure_ascii=False, indent=1)); return 0
    except IpadError as e:
        print(json.dumps({"error": str(e)})); return 1


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
