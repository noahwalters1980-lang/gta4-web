#!/usr/bin/env python3
"""Local preview of the GTA IV on the Web site.

Same routes as the deployed Worker (site-worker/index.js): /start sends you to
the installer for this computer, /download sends you to the newest release zip,
/api/latest returns its version. Everything else is the static file from this
folder.

Usage: python3 site/devserver.py [port]
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPOS = ["noahwalters1980-lang/gta4-web", "itzzace/gta4-web"]
FALLBACK = {
    "version": "v0.1.8",
    "name": "gta4-web-v0.1.8.zip",
    "size": 37122246,
    "url": "https://github.com/itzzace/gta4-web/releases/download/v0.1.8/gta4-web-v0.1.8.zip",
    "repo": "itzzace/gta4-web",
}
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
INSTALLERS = {
    "/start/win": ("install/win.bat", "GTA IV on the Web.bat"),
    "/start/mac": ("install/mac.command", "GTA IV on the Web.command"),
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def newest_release():
    opener = urllib.request.build_opener(NoRedirect)
    for repo in REPOS:
        try:
            request = urllib.request.Request(
                f"https://github.com/{repo}/releases/latest",
                headers={"User-Agent": "gta4-web-site"},
            )
            with opener.open(request, timeout=15) as response:
                location = response.headers.get("location", "")
        except urllib.error.HTTPError as error:
            location = error.headers.get("location", "")
        except Exception:
            continue
        match = re.search(r"/releases/tag/([^/?#]+)$", location or "")
        if not match:
            continue
        version = urllib.parse.unquote(match.group(1))
        name = f"gta4-web-{version}.zip"
        url = f"https://github.com/{repo}/releases/download/{version}/{name}"
        try:
            head = urllib.request.Request(
                url, method="HEAD", headers={"User-Agent": "gta4-web-site"}
            )
            with urllib.request.urlopen(head, timeout=20) as response:
                if response.status != 200:
                    continue
                size = int(response.headers.get("content-length") or 0)
        except Exception:
            continue
        return {"version": version, "name": name, "size": size, "url": url, "repo": repo}
    return FALLBACK


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=HERE, **kwargs)

    def send_json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("cache-control", "public, max-age=300")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_helper(self, body):
        with open(os.path.join(HERE, "install", "bridge.py"), "r", encoding="utf-8") as f:
            text = f.read().replace("{{BASE}}", f"http://localhost:{PORT}")
        data = text.encode()
        self.send_response(200)
        self.send_header("content-type", "text/plain; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if body:
            self.wfile.write(data)

    def send_installer(self, asset, name, body):
        with open(os.path.join(HERE, asset), "r", encoding="utf-8") as f:
            text = f.read().replace("{{BASE}}", f"http://localhost:{PORT}")
        data = text.encode()
        self.send_response(200)
        self.send_header("content-type", "application/octet-stream")
        self.send_header("content-disposition", f'attachment; filename="{name}"')
        self.send_header("content-length", str(len(data)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(data)

    def do_GET(self):
        if self.path == "/start":
            agent = self.headers.get("user-agent", "")
            mac = "Macintosh" in agent or "Mac OS X" in agent
            # (Linux and the Steam Deck: there is no installer yet, only the zip)
            linux = "Linux" in agent and "Android" not in agent
            self.send_response(302)
            self.send_header("location", "/download" if linux else "/start/mac" if mac else "/start/win")
            self.send_header("content-length", "0")
            self.end_headers()
            return
        if self.path in INSTALLERS:
            self.send_installer(*INSTALLERS[self.path], True)
            return
        if self.path == "/install/bridge.py":
            self.send_helper(True)
            return
        if self.path.split("?", 1)[0] == "/check":
            self.path = "/check.html"
            super().do_GET()
            return
        if self.path == "/api/latest":
            self.send_json(newest_release())
            return
        if self.path == "/download":
            self.send_response(302)
            self.send_header("location", newest_release()["url"])
            self.send_header("content-length", "0")
            self.end_headers()
            return
        super().do_GET()

    def do_HEAD(self):
        if self.path in INSTALLERS:
            self.send_installer(*INSTALLERS[self.path], False)
            return
        if self.path == "/install/bridge.py":
            self.send_helper(False)
            return
        if self.path == "/api/latest":
            self.send_response(200)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.end_headers()
            return
        if self.path == "/download":
            self.send_response(302)
            self.send_header("location", newest_release()["url"])
            self.end_headers()
            return
        super().do_HEAD()


if __name__ == "__main__":
    print(f"Serving {HERE} on http://0.0.0.0:{PORT}/")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
