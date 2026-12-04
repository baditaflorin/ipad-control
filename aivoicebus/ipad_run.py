#!/usr/bin/env python3
"""Fixed verbs for `aivoicebus run MACHINE -- ipad-VERB ARGS` (no model, no shell, arguments validated by run.d/*.json).

usage: ipad_run.py /path/to/ipadctl.py VERB [DEVICE] [URL] [TARGET]
Verbs (all one-shot, output is short text for the one [end] answer; the worker keeps at most 16000 bytes):
  devices                      every registered device and whether it answers
  status DEVICE                iOS, battery, orientation, locked, foreground app
  text DEVICE                  the visible labels on screen (cheap alternative to an image)
  home DEVICE                  go to the home screen
  open DEVICE URL              open the link in Safari on that device, then say what is on screen
  shot DEVICE TARGET           screenshot sent as a file to TARGET (host/tool.session) with `aivoicebus send --file`
  open-shot DEVICE URL TARGET  open the link, wait for it, then send the screenshot to TARGET
Nothing here types text, taps, enters a passcode or answers a dialog: those stay with an agent that has the full MCP.
"""
import importlib.util, json, os, shutil, subprocess, sys, time


def load(path):
    spec = importlib.util.spec_from_file_location("ipadctl", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def summary(m, limit=60):
    items = m.screen_text(400)
    labels, seen = [], set()
    for it in items:
        t = (it.get("label") or it.get("value") or "").strip()
        if t and t not in seen and it.get("type") in ("StaticText", "Button", "Link", "TextField", "Alert", "Cell", "NavigationBar", "Tab"):
            seen.add(t); labels.append(t if len(t) < 90 else t[:87] + "...")
    return "; ".join(labels[:limit])


def send_file(path, target, text):
    exe = shutil.which("aivoicebus") or os.path.expanduser("~/.local/bin/aivoicebus")
    r = subprocess.run([exe, "send", "--to", target, "--file", path, text], capture_output=True, text=True, timeout=90)
    return "sent to %s" % target if r.returncode == 0 else "send failed: " + (r.stderr or r.stdout).strip()[:200]


def main(a):
    m = load(a[0])
    verb, rest = a[1], a[2:]
    if verb == "devices":
        d = m.devices()
        print("default=%s " % d["default"] + " ".join("%s(%s,%s)" % (n, v["kind"], "up" if v["wda_up"] else "DOWN") for n, v in d["devices"].items()))
        return 0
    m.select_device(rest[0])
    if verb == "status":
        print(json.dumps(m.status(), ensure_ascii=False))
    elif verb == "text":
        print(m.active_app().get("bundleId", "?"), "|", summary(m))
    elif verb == "home":
        m.home(); print("home")
    elif verb in ("open", "open-shot"):
        m.open_url(rest[1]); time.sleep(4)
        line = "%s | %s" % (m.active_app().get("bundleId", "?"), summary(m, 25))
        if verb == "open-shot":
            shot = m.screenshot(max_width=1024)
            line += " | " + send_file(shot, rest[2], "screenshot of %s after opening %s" % (rest[0], rest[1]))
        print(line)
    elif verb == "shot":
        shot = m.screenshot(max_width=1024)
        print(send_file(shot, rest[1], "screenshot of %s" % rest[0]))
    else:
        print("unknown verb"); return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # one line for the answer message
        print("error: %s: %s" % (type(e).__name__, e)); sys.exit(1)
