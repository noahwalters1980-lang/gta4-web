#!/usr/bin/env python3
"""GTA IV on the Web: the small helper that lets the website start the game.

The site is on the web; the game is on this computer. A web page cannot start a
program, so this helper listens on http://127.0.0.1:8766 and does it when the
page asks:

  GET /health     { ok, game, iso, tu, phase }   is the game here, is it running
  GET /play       starts the game (once) and shows a page that follows it
  GET /state      { phase, error }               for that page

It also starts itself at login, so the Play button keeps working after a
restart:

  python3 bridge.py --install     (the download does this for you)
  python3 bridge.py --uninstall

Everything stays on this computer. Nothing is uploaded.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.abspath(__file__)
PORT = 8766
GAME_PORT = 8765
GAME_URL = f"http://localhost:{GAME_PORT}/"
LOG = os.path.join(HERE, "bridge.log")
SITE = "{{BASE}}"
if not SITE.startswith("http"):
    SITE = "https://gta-iv-on-the-web-2rfosg.freebuff.site"
BUILD = os.path.join(HERE, "web", "build", "link", "gta4.wasm")
FILES = os.path.join(HERE, "game-files")
SITE_HOST = urlparse(SITE).hostname or ""
PREVIEW_HOST = "gta-iv-on-the-web-2rfosg-preview.freebuff.site"

STATE = {"phase": "idle", "error": ""}


def allowed(host):
    """This computer, and the site that installed the helper."""
    host = (host or "").lower()
    return host in ("127.0.0.1", "localhost", "::1", SITE_HOST, PREVIEW_HOST)
LOCK = threading.Lock()
LOG_LOCK = threading.Lock()


def log(message):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n"
    try:
        with LOG_LOCK:
            if os.path.exists(LOG) and os.path.getsize(LOG) > 1 << 20:
                os.replace(LOG, LOG + ".1")
            with open(LOG, "a", encoding="utf-8", errors="replace") as handle:
                handle.write(line)
    except OSError:
        pass


def listening(port=GAME_PORT):
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


WIDE = {"result": None, "busy": False}


def look_wide():
    """The disc and the update anywhere on this computer, with the launcher's
    own search: every folder, every drive. Can take a minute on a full drive,
    so it runs in the background, once."""
    found = (False, False)
    try:
        sys.path.insert(0, HERE)
        import play  # the launcher that came with the game
        disc, _kind = play.find_source()
        update = False
        loose = [path for path in play.search([play.UPDATE_NAME.lower(), "tu_*.bin", "tu_*"])
                 if not path.lower().endswith((".zip", ".7z", ".rar"))]
        if loose:
            update = True
        else:
            update = any(play.zip_updates(path) for path in play.search(["*.zip"]))
        found = (bool(disc), bool(update))
    except Exception as error:  # noqa: BLE001
        log(f"the look at the whole computer failed: {error}")
    WIDE["result"] = found
    log(f"looked at the whole computer: disc={found[0]} update={found[1]}")


def wide_files():
    """(disc image, title update) anywhere on this computer. The first answer
    is false while the background look runs."""
    if WIDE["result"] is not None:
        return WIDE["result"]
    if not WIDE["busy"]:
        WIDE["busy"] = True
        threading.Thread(target=look_wide, daemon=True).start()
    return (False, False)


def game_files():
    """(disc image, title update) in game-files: a quick check, then the whole
    computer when they are elsewhere (the disc never has to be moved)."""
    iso = tu = False
    try:
        for name in os.listdir(FILES):
            full = os.path.join(FILES, name)
            if not os.path.isfile(full):
                continue
            if name.lower().endswith((".iso", ".img")) and os.path.getsize(full) >= 6 << 30:
                iso = True
            elif name.upper().startswith("TU_1A581VI"):
                tu = True
            elif name.lower().endswith(".zip"):
                in_disc, in_update = zip_files(full)
                iso = iso or in_disc
                tu = tu or in_update
    except OSError:
        pass
    if not (iso and tu):
        wide_iso, wide_tu = wide_files()
        iso = iso or wide_iso
        tu = tu or wide_tu
    return iso, tu


def zip_files(path):
    """(disc image, title update) inside a zip? The launcher unzips them when
    it starts."""
    disc = update = False
    try:
        # (a zip holding a game disc cannot be small: skip the small ones fast)
        if os.path.getsize(path) < (6 << 30) // 4:
            return disc, update
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if name.lower().endswith((".iso", ".img")) and info.file_size >= 6 << 30:
                    disc = True
                elif name.upper().startswith("TU_1A581VI"):
                    update = True
    except (zipfile.BadZipFile, OSError, RuntimeError):
        pass
    return disc, update


def spawn(program):
    """Start a Python script here, detached, with no window and no console."""
    kwargs = {
        "cwd": HERE,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen([sys.executable] + program, **kwargs)


def start_game():
    """Start the local game server, then let the page open it. Returns an error text or ''."""
    sys.path.insert(0, HERE)
    try:
        import importlib
        import play  # the launcher that came with the game: same search rules
        # (a new play.py from an update is used at once, not the copy loaded earlier)
        play = importlib.reload(play)
    except Exception as error:  # noqa: BLE001
        return f"The launcher is missing from this folder ({error}). Download the game again."
    if not os.path.isfile(BUILD):
        return ("The game is not in this folder yet. Download it again from " + SITE + "/#download")
    print("Looking for your GTA IV files...", flush=True)
    # (find_source also looks inside zips; an older play.py has find_disc only)
    finder = getattr(play, "find_source", play.find_disc)
    disc, kind = finder()
    find_update = getattr(play, "find_update", None)
    if find_update:
        update = find_update()
    else:
        update = play.pick(
            [path for path in play.search([play.UPDATE_NAME.lower(), "tu_*.bin", "tu_*"])
             if not path.lower().endswith((".zip", ".7z", ".rar"))],
            play.UPDATE_SIZE,
            play.UPDATE_NAME,
        )
    if not disc or not os.path.isfile(disc):
        seen = []
        try:
            seen = play.near_misses()
        except Exception:  # noqa: BLE001
            seen = []
        return (
            "No GTA IV disc image found on this computer.\n\nThe launcher looked in your "
            "Downloads, Desktop, Documents and Movies folders, in "
            + FILES
            + ", in the folder Chrome saves downloads to, and in every folder on every drive "
            "it can read.\n\n"
            "Your GTA IV Xbox 360 disc image can stay in any folder: nothing has to be moved. "
            "It can be an .iso or .img file, or a .zip that holds one (the launcher unzips it). "
            "Any region works (USA, Europe, Australia, Japan). It must be the Xbox 360 disc. "
            "A .7z or .rar file needs unzipping first, and a download that is still running "
            "(its name ends in .crdownload) must finish.\n\n"
            + ("What was looked at, and why it did not work:\n"
               + "\n".join("  - " + line for line in seen) if seen else "")
        )
    if kind == "zip":
        # (unzips it into game-files first, where the game can read it)
        try:
            disc, kind = play.ready_disc(disc, kind)
        except play.Problem as problem:
            return str(problem)
    if kind == "other":
        return (
            f"{os.path.basename(disc)} is an Xbox 360 disc, but not GTA IV.\n\n"
            "Use your GTA IV Xbox 360 disc image; any region works."
        )
    if not update and hasattr(play, "fetch_update"):
        # (this adds silence of a minute at most, then the page goes on)
        try:
            update = play.fetch_update()
        except Exception as error:  # (the page must always get a result)
            print(f"Title Update 8 download failed: {error}", flush=True)
    disc, note = play.adopt(disc)
    if note:
        print(note, flush=True)
    if not update or not os.path.isfile(update):
        return (
            "No Title Update 8 found.\n\nThe launcher tried to get it from the web and could not. "
            "Check the internet connection, then press Play again: it does this step alone.\n\n"
            "Only to do it by hand: the USA disc needs "
            + play.UPDATE_NAME
            + " (3,715,072 bytes). The site's Help page shows where it is:\n"
            + SITE
            + "/#title-update"
        )
    if os.path.getsize(update) != play.UPDATE_SIZE:
        # (a PAL or Japanese disc has another Title Update 8: let the game judge it)
        log(f"title update is {os.path.getsize(update)} bytes, not {play.UPDATE_SIZE}: trying it")
    serve = os.path.join(HERE, "web", "scripts", "serve.py")
    key = os.path.join(HERE, "LibertyRecompLib", "aes_key.bin")
    args = [
        "-I",
        serve,
        os.path.join(HERE, "web", "build", "link"),
        disc,
        update,
        key,
        str(GAME_PORT),
    ]
    log("starting the game: " + disc)
    process = spawn(args)
    for _ in range(150):
        if listening():
            log("the game server is up")
            return ""
        if process.poll() is not None:
            log(f"the game server stopped with code {process.returncode}")
            return "The game stopped before it started. Download it again from the site."
        time.sleep(0.2)
    return "The game is taking too long to start. Press Play again."


def started():
    """Start the game in a background thread; the page follows /state."""
    with LOCK:
        if STATE["phase"] in ("starting", "running") and (
            STATE["phase"] == "starting" or listening()
        ):
            return
        if listening():
            STATE["phase"] = "running"
            STATE["error"] = ""
            return
        STATE["phase"] = "starting"
        STATE["error"] = ""

    def run():
        error = start_game()
        STATE["error"] = error or ""
        STATE["phase"] = "error" if error else "running"

    threading.Thread(target=run, daemon=True).start()


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>GTA IV is starting</title>
<style>
 body {{ font: 17px/1.55 -apple-system, "Segoe UI", system-ui, sans-serif; background: #101114;
        color: #ece9e2; max-width: 640px; margin: 0 auto; padding: 48px 22px; }}
 h1 {{ font-size: 30px; line-height: 1.1; margin: 0 0 14px; }}
 p {{ margin: 0 0 14px; color: #b9b6ae; }}
 #e {{ color: #ff6b5a; white-space: pre-wrap; }}
 a {{ color: #f5b301; }}
</style></head><body>
<h1 id="h">Starting GTA IV&hellip;</h1>
<p id="p">The game opens here in a few seconds. The first start takes longer.</p>
<p id="e" hidden></p>
<p><a href="{site}/#help">If it does not start, read this</a> &middot;
<a href="{game}report">Copy a report</a></p>
<script>
var tries = 0, box = document.getElementById('e'), head = document.getElementById('h');
function show(text) {{
  head.textContent = 'GTA IV did not start';
  box.hidden = false;
  box.textContent = text;
}}
function poll() {{
  fetch('/state?t=' + Date.now(), {{ cache: 'no-store' }})
    .then(function (r) {{ return r.json(); }})
    .then(function (d) {{
      if (d.phase === 'running') {{
        document.getElementById('p').textContent = 'GTA IV is ready. Opening it...';
        location.replace('{game}');
        return;
      }}
      if (d.phase === 'error') {{ show(d.error || 'Try again.'); return; }}
      if (++tries < 1200) {{
        if (tries === 8) {{
          document.getElementById('p').textContent =
            'Still starting. If your disc image is still in a .zip, the launcher unzips ' +
            'it first: this can take a few minutes.';
        }}
        setTimeout(poll, 400);
        return;
      }}
      show('The game is taking too long. Press Play on the site again.');
    }})
    .catch(function () {{ show('The helper stopped. Open the game folder and run Play GTA IV there.'); }});
}}
poll();
</script></body></html>"""

INFO = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>GTA IV on the Web helper</title>
<style>body{{font:17px/1.55 -apple-system,"Segoe UI",system-ui,sans-serif;background:#101114;color:#ece9e2;
max-width:640px;margin:0 auto;padding:48px 22px}}a{{color:#f5b301}}</style></head><body>
<h1>GTA IV on the Web</h1>
<p>The helper for the Play button is running on this computer. The game is at
<a href="{game}">{game}</a>.</p>
<p>Press Play GTA IV on <a href="{site}">{site}</a>.</p>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20

    def log_message(self, fmt, *args):
        pass

    def cors(self):
        origin = self.headers.get("Origin")
        self.send_header("Access-Control-Allow-Origin", origin or "*")
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")

    def ours(self):
        """Only this site (and this computer) may start the game."""
        origin = self.headers.get("Origin")
        if origin:
            return allowed(urlparse(origin).hostname)
        # (a top-level navigation has no Origin: check where it came from)
        referer = self.headers.get("Referer")
        if referer:
            return allowed(urlparse(referer).hostname)
        return True

    def reply(self, body, ctype, status=200):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_OPTIONS(self):
        if not self.ours():
            return self.reply("no", "text/plain", 403)
        self.send_response(204)
        self.cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.route()

    def do_HEAD(self):
        self.route()

    def do_POST(self):
        self.route()

    def route(self):
        if not self.ours():
            return self.reply("no", "text/plain", 403)
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/health":
            iso, tu = game_files()
            return self.reply(
                json.dumps(
                    {
                        "ok": True,
                        "game": os.path.isfile(BUILD),
                        "iso": iso,
                        "tu": tu,
                        "phase": STATE["phase"],
                        "running": listening(),
                    }
                ),
                "application/json",
            )
        if path == "/state":
            return self.reply(
                json.dumps({"phase": STATE["phase"], "error": STATE["error"]}),
                "application/json",
            )
        if path == "/play":
            started()
            return self.reply(PAGE.format(site=SITE, game=GAME_URL), "text/html; charset=utf-8")
        if path == "/":
            return self.reply(INFO.format(site=SITE, game=GAME_URL), "text/html; charset=utf-8")
        return self.reply("not found", "text/plain", 404)


def serve():
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        return  # (already running: that is the normal case)
    server.daemon_threads = True
    log(f"helper listening on http://127.0.0.1:{PORT}")
    server.serve_forever()


def python_windowed():
    if os.name != "nt":
        return sys.executable
    windowed = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return windowed if os.path.isfile(windowed) else sys.executable


def autostart():
    if sys.platform == "darwin":
        return os.path.join(
            os.path.expanduser("~"), "Library", "LaunchAgents", "com.gta4web.helper.plist"
        )
    if os.name == "nt":
        home = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(
            home,
            "Microsoft",
            "Windows",
            "Start Menu",
            "Programs",
            "Startup",
            "GTA IV on the Web helper.vbs",
        )
    return ""


PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.gta4web.helper</string>
  <key>ProgramArguments</key>
  <array><string>{python}</string><string>{script}</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict></plist>
"""


def install_autostart():
    path = autostart()
    if not path:
        return ""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if sys.platform == "darwin":
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    PLIST.format(
                        python=escape(sys.executable), script=escape(SCRIPT), log=escape(LOG)
                    )
                )
            subprocess.run(["launchctl", "unload", path], capture_output=True, check=False)
            subprocess.run(["launchctl", "load", path], capture_output=True, check=False)
        elif os.name == "nt":
            quote = '"'
            run = (
                "sh.Run "
                + quote * 3
                + python_windowed()
                + quote * 2
                + " "
                + quote * 2
                + SCRIPT
                + quote * 3
                + ", 0, False"
            )
            with open(path, "w", encoding="ascii", errors="replace") as handle:
                handle.write('Set sh = CreateObject("WScript.Shell")\r\n' + run + "\r\n")
        return path
    except OSError as error:
        log(f"could not install the autostart entry: {error}")
        return ""


def remove_autostart():
    path = autostart()
    if not path:
        return False
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def stop_old():
    """Stop a helper that an older install left running: it holds the old code,
    so it would keep saying that no disc image was found."""
    if not listening(PORT):
        return False
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
            for line in out.splitlines():
                parts = line.split()
                if (len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].endswith(":" + str(PORT))
                        and parts[3].upper() == "LISTENING"):
                    subprocess.run(["taskkill", "/F", "/PID", parts[4]], capture_output=True,
                                   creationflags=0x08000000)  # (no console window)
        else:
            pids = []
            for command in (["lsof", "-ti", f"tcp:{PORT}"], ["ss", "-ltnp"]):
                try:
                    out = subprocess.run(command, capture_output=True, text=True).stdout
                except OSError:
                    continue
                if command[0] == "lsof":
                    pids = out.split()
                else:
                    for line in out.splitlines():
                        if f":{PORT} " in line and "pid=" in line:
                            pids.append(line.split("pid=")[1].split(",")[0])
                if pids:
                    break
            for pid in pids:
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except (OSError, ValueError):
                    pass
    except (OSError, ValueError):
        pass
    for _ in range(25):
        if not listening(PORT):
            return True
        time.sleep(0.2)
    return not listening(PORT)


def install():
    if stop_old():
        log("stopped the older helper")
        # (the new code must answer, not the copy that was running since last time)
    if not listening(PORT):
        spawn([SCRIPT])
        for _ in range(25):
            if listening(PORT):
                break
            time.sleep(0.2)
    path = install_autostart()
    if not listening(PORT) and path and os.name == "nt":
        try:
            subprocess.Popen(["wscript", path])
            for _ in range(25):
                if listening(PORT):
                    break
                time.sleep(0.2)
        except OSError:
            pass
    ok = listening(PORT)
    log(f"installed: helper={'up' if ok else 'down'} autostart={path or 'none'}")
    print(f"Helper: {'running' if ok else 'not running'}")
    if path:
        print(f"Starts with this computer: {path}")
    return 0 if ok else 1


def main():
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    if "--install" in sys.argv:
        sys.exit(install())
    if "--uninstall" in sys.argv:
        removed = remove_autostart()
        print("Removed from startup." if removed else "Nothing to remove from startup.")
        sys.exit(0)
    log("bridge.py started")
    serve()


if __name__ == "__main__":
    main()
