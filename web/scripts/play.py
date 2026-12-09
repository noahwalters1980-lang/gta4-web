#!/usr/bin/env python3
"""Starts GTA IV on the Web from a release folder.

Finds your Xbox 360 disc image and Title Update 8 without any folder work: it
looks in game-files/, the release folder, your Downloads, Desktop, Documents,
Movies and any mounted drive. Any region of the disc is accepted (the launcher
reads its title ID, not its name or size). The disc it finds is linked into
game-files/ so that the next start needs no search and no copy. Then it starts
the local server (serve.py) and opens the game in your browser.

Usage: play.py [disc image] [title update]      (GTA4_WEB_LAN=1: also on your Wi-Fi)
"""

import fnmatch
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
# (the release folder: play.py sits at its top, serve.py in web/scripts)
ROOT = HERE if os.path.isdir(os.path.join(HERE, "web")) else os.path.abspath(os.path.join(HERE, "..", ".."))
FILES = os.path.join(ROOT, "game-files")
MODS = os.path.join(FILES, "mods")  # (mod files, same paths as in the installed game)
PORT = 8765  # (the browser keeps the install per address: keep it the same)
UPDATE_NAME, UPDATE_SIZE = "TU_1A581VI_000000K000000.0000000000205", 3715072
# (the Xbox 360 disc: the volume descriptor's magic, where its game partition
# starts in the common layouts, and GTA IV's title ID in default.xex - the same
# in every region, which is what makes any region acceptable)
SECTOR = 2048
DISC_MAGIC = b"MICROSOFT*XBOX*MEDIA"
PARTITIONS = (0xFD90000, 0x2080000, 0x18300000, 0)
TITLE_IDS = (bytes.fromhex("F2075454"), bytes.fromhex("545407F2"))  # 0x545407F2
XEX_HEAD = 64 * 1024

# (a release folder is not where a normal person keeps a disc image: look around)
HOME = os.path.expanduser("~")
SKIP = {"node_modules", "appdata", "library", "venv", "site-packages", "windows", "program files",
        "program files (x86)", "system volume information", "$recycle.bin"}
SEARCH = [FILES, ROOT]
SEARCH += [os.path.join(HOME, name) for name in
           ("Downloads", "Desktop", "Documents", "Movies", "OneDrive/Downloads", "OneDrive/Desktop",
            "OneDrive/Documents")]
SEARCH += ["/Volumes", "/media", "/run/media"]


def stop(message):
    # (the Windows launcher waits for a key after an error; Terminal stays open)
    print("\n" + message + "\n")
    sys.exit(1)


def search(patterns, depth=2):
    """Every file under the search folders that matches one of the patterns."""
    found = []
    for base in SEARCH:
        if not os.path.isdir(base):
            continue
        base_depth = base.rstrip(os.sep).count(os.sep)
        for root, dirs, names in os.walk(base, onerror=lambda _e: None):
            if root.count(os.sep) - base_depth >= depth:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP]
            for name in names:
                low = name.lower()
                if any(fnmatch.fnmatch(low, pattern) for pattern in patterns):
                    found.append(os.path.join(root, name))
    return found


def inspect(path):
    """'gta4' for a GTA IV Xbox 360 disc image, 'other' for another Xbox 360
    disc, 'unknown' when the disc's file table cannot be read."""
    try:
        with open(path, "rb") as f:
            for base in PARTITIONS:
                f.seek(base + 32 * SECTOR)
                if f.read(20) != DISC_MAGIC:
                    continue
                f.seek(base + 32 * SECTOR + 20)
                root_sector, root_size = struct.unpack("<II", f.read(8))
                if not root_sector or root_size > (1 << 22):
                    return "other"
                f.seek(base + root_sector * SECTOR)
                table = f.read(root_size)
                pending, seen = [0], set()
                while pending:
                    offset = pending.pop()
                    if offset in seen or offset + 14 > len(table):
                        continue
                    seen.add(offset)
                    left, right, start, length, attrs, name_len = struct.unpack_from("<HHIIBB", table, offset)
                    name = table[offset + 14: offset + 14 + name_len].decode("latin-1").lower()
                    if name == "default.xex" and not attrs & 0x10:
                        f.seek(base + start * SECTOR)
                        head = f.read(XEX_HEAD)
                        if head[:4] != b"XEX2":
                            return "other"
                        return "gta4" if any(mark in head for mark in TITLE_IDS) else "other"
                    if left:
                        pending.append(left * 4)
                    if right:
                        pending.append(right * 4)
                return "other"  # (an Xbox 360 disc with no default.xex at its root)
    except (OSError, struct.error):
        return "unknown"
    return "unknown"


def find_disc():
    """The best disc image on this computer, with inspect()'s verdict."""
    best = None
    for path in search(["*.iso", "*.img"]):
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size < 6 * (1 << 30):  # (a game disc is a DVD-9: smaller files are not it)
            continue
        kind = inspect(path)
        inside = os.path.abspath(path).startswith(FILES + os.sep)
        rank = (kind == "gta4", inside, size)
        if best is None or rank > best[0]:
            best = (rank, path, kind)
    return (best[1], best[2]) if best else (None, "unknown")


def adopt(path):
    """Links the disc into game-files/ (a hard link: no copy, no extra space),
    so the folder holds it and the next start needs no search."""
    path = os.path.abspath(path)
    target = os.path.join(FILES, os.path.basename(path))
    if path.startswith(FILES + os.sep):
        return path, ""
    os.makedirs(FILES, exist_ok=True)
    if os.path.exists(target):
        try:
            if os.path.getsize(target) == os.path.getsize(path):
                return target, f"Found it in game-files: {target}"
        except OSError:
            pass
        return path, f"Using it where it is: {path}"
    try:
        os.link(path, target)
        return target, f"Linked into game-files: {target}"
    except OSError:
        # (another drive, or a file system without links: use it where it is)
        return path, f"Using it where it is: {path}"


def pick(candidates, size, name=None):
    """The file with the expected name, else the one with the expected size."""
    if name:
        for path in candidates:
            if os.path.basename(path) == name:
                return path
    for path in candidates:
        try:
            if os.path.getsize(path) == size:
                return path
        except OSError:
            pass
    return candidates[0] if candidates else None


def main():
    sys.stdout.reconfigure(line_buffering=True)
    lan = os.environ.get("GTA4_WEB_LAN") == "1"
    if sys.version_info < (3, 8):
        stop("Python 3.8 or newer is needed (python.org).")
    if len(sys.argv) > 1:
        disc, kind = sys.argv[1], inspect(sys.argv[1])
    else:
        print("Looking for your GTA IV disc image...")
        disc, kind = find_disc()
    if len(sys.argv) > 2:
        update = sys.argv[2]
    else:
        print("Looking for Title Update 8...")
        update = pick(search([UPDATE_NAME.lower(), "tu_*.bin", "tu_*"]), UPDATE_SIZE, UPDATE_NAME)
    if not disc or not os.path.isfile(disc):
        stop("No disc image found.\n\n"
             "Put your GTA IV Xbox 360 .iso in this folder:\n"
             f"  {FILES}\n"
             "or in Downloads, Desktop or Documents. The launcher finds it there, and links it "
             "into that folder for you: nothing is copied or moved.\n"
             "Any region works (USA, Europe, Australia, Japan). It must be the Xbox 360 disc, "
             "not PC or PS3.")
    if kind == "other":
        stop(f"{os.path.basename(disc)} is an Xbox 360 disc, but not GTA IV.\n\n"
             "Use your GTA IV Xbox 360 disc image; any region works.")
    if kind == "unknown":
        print(f"Warning: {os.path.basename(disc)} does not look like an Xbox 360 disc image. "
              "Trying it anyway.")
    if not update or not os.path.isfile(update):
        stop("No Title Update 8 found.\n\n"
             f"Put {UPDATE_NAME} in this folder:\n"
             f"  {FILES}\n"
             "and run this again.")
    disc, note = adopt(disc)
    if note:
        print(note)
    if os.path.getsize(update) != UPDATE_SIZE:
        print(f"Warning: {os.path.basename(update)} is {os.path.getsize(update):,} bytes; Title Update 8 is "
              f"{UPDATE_SIZE:,}.")
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            print(f"Already running: opening http://localhost:{PORT}/")
            webbrowser.open(f"http://localhost:{PORT}/")
            return
    serve = os.path.join(ROOT, "web", "scripts", "serve.py")
    site = os.path.join(ROOT, "web", "build", "link")
    if not os.path.isfile(os.path.join(site, "gta4.wasm")):
        # (GitHub's "Source code" download has no build in it)
        stop("The game isn't built in this folder. Download gta4-web-<version>.zip from the Releases page "
             "(not \"Source code\"), unzip it and run Play GTA IV from there.")
    key = os.path.join(ROOT, "LibertyRecompLib", "aes_key.bin")
    # (made here so the folder is easy to find; the server lists what is in it)
    os.makedirs(MODS, exist_ok=True)
    print(f"\nDisc:          {disc}\nTitle Update:  {update}\nMods:          {MODS}\n")
    if lan:
        print("Wi-Fi mode: the server prints the addresses to open below.")
    else:
        print(f"GTA IV is at http://localhost:{PORT}/ - open it in Chrome or Edge.")
    print("The first start installs the game into the browser (a few minutes). Keep this window open while you "
          "play; close it to stop.\n")
    server = subprocess.Popen([sys.executable, "-I", serve, site, disc, update, key, str(PORT)])

    def open_page():
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", PORT)) == 0:
                    webbrowser.open(f"http://localhost:{PORT}/")
                    return
            time.sleep(0.2)

    if not lan:
        threading.Thread(target=open_page, daemon=True).start()
    try:
        server.wait()
    except KeyboardInterrupt:
        server.terminate()


if __name__ == "__main__":
    main()
