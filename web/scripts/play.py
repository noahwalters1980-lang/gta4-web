#!/usr/bin/env python3
"""Starts GTA IV on the Web from a release folder.

Finds your Xbox 360 disc image and Title Update 8 without any folder work: it
looks on the whole computer, in any folder: your Downloads, Desktop, Documents
and Movies, the folder Chrome saves downloads to, game-files/, and every folder
on every drive. Nothing has to be moved. Any region of the disc is accepted (the launcher
reads its title ID, not its name or size). A disc image that is still inside a
.zip comes out into game-files/ first, and the zip stays as it is. The disc it
finds is linked into game-files/ so that the next start needs no search and no
copy. Then it starts the local server (serve.py) and opens the game in your
browser.

Usage: play.py [disc image] [title update]      (GTA4_WEB_LAN=1: also on your Wi-Fi)
       play.py --mods                           (list the mods, then stop)
"""

import datetime
import fnmatch
import hashlib
import json
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
# (the release folder: play.py sits at its top, serve.py in web/scripts)
ROOT = HERE if os.path.isdir(os.path.join(HERE, "web")) else os.path.abspath(os.path.join(HERE, "..", ".."))
# (the log the report page reads: in the game folder, where serve.py looks)
LOG = os.path.join(ROOT, "gta4-log.txt")
LOG_OLD = os.path.join(ROOT, "gta4-log-old.txt")
FILES = os.path.join(ROOT, "game-files")
MODS = os.path.join(FILES, "mods")  # (mod files, same paths as in the installed game)
MODS_MAX = 256 << 20  # (serve.py mounts this much; more is left out)
BAD_EXT = (".asi", ".dll", ".dylib", ".so", ".lua", ".cs", ".vb")  # (PC plugin, not game data)
PORT = 8765  # (the browser keeps the install per address: keep it the same)
UPDATE_NAME, UPDATE_SIZE = "TU_1A581VI_000000K000000.0000000000205", 3715072
# (the free patch Microsoft sent to the USA disc, in a zip that holds all four
# regions; the MD5 is the one the project's own documentation lists for it)
UPDATE_URL = "https://download.digiex.net/Consoles/Xbox360/TitleUpdates/GrandTheftAutoIV545407F2_TU8.zip"
UPDATE_MD5 = "f041b5f6721d7ee578560bac21668826"
# (the Xbox 360 disc: the volume descriptor's magic, where its game partition
# starts in the common layouts, and GTA IV's title ID in default.xex - the same
# in every region, which is what makes any region acceptable)
SECTOR = 2048
DISC_MAGIC = b"MICROSOFT*XBOX*MEDIA"
PARTITIONS = (0xFD90000, 0x2080000, 0x18300000, 0)
TITLE_IDS = (bytes.fromhex("F2075454"), bytes.fromhex("545407F2"))  # 0x545407F2
XEX_HEAD = 64 * 1024
DISC_MIN = 6 << 30  # (a game disc is a DVD-9: smaller files are not it)
ZIP_HEADROOM = 256 << 20  # (free space kept beside a disc image taken out of a zip)

# (a release folder is not where a normal person keeps a disc image: look around,
# on every drive, and in any folder. The disc never has to be moved.)
HOME = os.path.expanduser("~")
SKIP = {"node_modules", "appdata", "library", "venv", "site-packages", "windows", "windows.old",
        "program files", "program files (x86)", "programdata", "$recycle.bin", "recovery",
        "system volume information", "$windows.~bt", "$windows.~ws", "perflogs", "config.msi"}
SEARCH = [(FILES, 8), (ROOT, 4)]
SEARCH += [(os.path.join(HOME, name), 6) for name in
           ("Downloads", "Desktop", "Documents", "Movies", "OneDrive/Downloads", "OneDrive/Desktop",
            "OneDrive/Documents")]
SEARCH += [(HOME, 8)]
SEARCH += [(path, 8) for path in ("/Volumes", "/media", "/run/media", "/mnt")]
SEARCH_SECONDS = 120  # (one look at the whole computer, once per run)
SCANNED = None


def drives():
    """Every drive a player can keep a disc image on: fixed and removable.
    (Windows drive letters; macOS and Linux use the folders above.)"""
    found = []
    if os.name != "nt":
        return found
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            if not mask & (1 << index):
                continue
            root = letter + ":\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) in (2, 3):  # (removable, fixed)
                found.append(root)
    except (AttributeError, OSError, ValueError):
        found = [letter + ":\\" for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(letter + ":\\")]
    return found


SEARCH += [(drive, 8) for drive in drives()]


def chrome_downloads():
    """The folder Chrome, Edge, Brave or Chromium saves downloads to, from the
    browser's own settings: a player may have changed it, or picked it on
    another drive. Empty when no browser says where it saves."""
    found = []
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(HOME, "AppData", "Local")
        places = [os.path.join(base, *parts) for parts in (
            ("Google", "Chrome", "User Data"), ("Microsoft", "Edge", "User Data"),
            ("BraveSoftware", "Brave-Browser", "User Data"), ("Chromium", "User Data"))]
    elif sys.platform == "darwin":
        support = os.path.join(HOME, "Library", "Application Support")
        places = [os.path.join(support, *parts) for parts in (
            ("Google", "Chrome"), ("Microsoft Edge"), ("BraveSoftware", "Brave-Browser"), ("Chromium",))]
    else:
        config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
        places = [os.path.join(config, *parts) for parts in (
            ("google-chrome",), ("microsoft-edge",), ("BraveSoftware", "Brave-Browser"), ("chromium",))]
    for place in places:
        if not os.path.isdir(place):
            continue
        try:
            profiles = [name for name in os.listdir(place)
                        if name == "Default" or name.lower().startswith("profile")]
        except OSError:
            continue
        for profile in sorted(profiles):
            try:
                with open(os.path.join(place, profile, "Preferences"), encoding="utf-8", errors="replace") as f:
                    folder = ((json.load(f).get("download") or {}).get("default_directory") or "").strip()
            except (OSError, ValueError, AttributeError):
                continue
            if folder and os.path.isdir(folder) and folder not in found:
                found.append(folder)
    return found


SEARCH += [(folder, 6) for folder in chrome_downloads()]


def scan():
    """Every file on this computer that could be the disc image, a zip, or the
    update, from one walk of the folders above. Looked at once per run, and
    given up after SEARCH_SECONDS: the usual folders come first, then the rest
    of every drive. Nothing is opened here."""
    global SCANNED
    if SCANNED is not None:
        return SCANNED
    found, seen = [], set()
    # (the folders already searched: a drive walk skips them)
    skip_here = {os.path.abspath(path) for path in (FILES, ROOT, HOME)}
    end = time.time() + SEARCH_SECONDS
    for base, depth in SEARCH:
        base = os.path.abspath(base)
        if not os.path.isdir(base):
            continue
        base_depth = base.rstrip(os.sep).count(os.sep)
        if base_depth == 0 and base.endswith(os.sep):
            base_depth = 1  # ("C:\\": its files are one level down)
        for root, dirs, names in os.walk(base, onerror=lambda _e: None):
            if time.time() > end:
                break
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP
                       and os.path.abspath(os.path.join(root, d)) not in skip_here]
            if root.count(os.sep) - base_depth >= depth:
                dirs[:] = []
            for name in names:
                low = name.lower()
                if not (low.endswith((".iso", ".img", ".zip")) or low.startswith("tu_")):
                    continue
                full = os.path.join(root, name)
                if full in seen:
                    continue
                seen.add(full)
                found.append(full)
        if time.time() > end:
            break
    SCANNED = found
    return found


def stop(message):
    # (the Windows launcher waits for a key after an error; Terminal stays open)
    print("\n" + message + "\n")
    if os.path.isfile(LOG):
        print(f"This text is also in {LOG} - send that file when you ask for help.\n")
    sys.exit(1)


class Problem(Exception):
    """Something the launcher cannot do, with a message a person can act on."""


def size_text(size):
    """'7.8 GB', or '4 MB' under a gigabyte, for a message about space."""
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def base_name(member):
    """The file name from a zip member (some zips use backslashes)."""
    return member.replace("\\", "/").rsplit("/", 1)[-1]


def safe_name(member):
    """A file name that Windows, macOS and Linux all accept."""
    name = "".join(c for c in base_name(member) if c.isprintable() and c not in '<>:"/\\|?*').strip()
    return name or "gta4-disc.iso"


def discard(path):
    """Removes a part-made file: it is ours, so nothing of the player's is lost."""
    try:
        os.remove(path)
    except OSError:
        pass


class Log:
    """Everything the launcher prints, also in gta4-log.txt: the report page
    (http://localhost:8765/report) reads it, and a person can send it."""

    def __init__(self, stream, file):
        self.stream, self.file = stream, file

    def write(self, text):
        self.stream.write(text)
        self.file.write(text)
        return len(text)

    def flush(self):
        self.stream.flush()
        self.file.flush()


def start_log(rotate=True):
    """Starts gta4-log.txt: this run, with the last run kept as gta4-log-old.txt.
    A run that finds the game already up adds to it instead: the server that is
    running keeps its own report."""
    try:
        if rotate and os.path.isfile(LOG):
            os.replace(LOG, LOG_OLD)
        # (line buffered: if the run is killed, the log still holds the lines)
        file = open(LOG, "w" if rotate else "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return
    sys.stdout = Log(sys.stdout, file)
    print(f"GTA IV on the Web - {datetime.datetime.now():%Y-%m-%d %H:%M:%S}")
    print(f"{platform.platform()} | Python {platform.python_version()} | {ROOT}")


def search(patterns):
    """Every file on this computer whose name matches one of the patterns."""
    return [path for path in scan()
            if any(fnmatch.fnmatch(os.path.basename(path).lower(), pattern) for pattern in patterns)]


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
        if size < DISC_MIN:  # (a game disc is a DVD-9: smaller files are not it)
            continue
        kind = inspect(path)
        inside = os.path.abspath(path).startswith(FILES + os.sep)
        rank = (kind == "gta4", inside, size)
        if best is None or rank > best[0]:
            best = (rank, path, kind)
    return (best[1], best[2]) if best else (None, "unknown")


def zip_discs(path):
    """The disc images inside a zip: (member name, size), best first. Empty
    when the file is not a zip, or holds no disc image."""
    try:
        # (a zip holding a game disc cannot be small: skip the small ones fast)
        if os.path.getsize(path) < DISC_MIN // 4:
            return []
        with zipfile.ZipFile(path) as archive:
            discs = [(info.filename, info.file_size) for info in archive.infolist()
                     if not info.is_dir()
                     and base_name(info.filename).lower().endswith((".iso", ".img"))
                     and info.file_size >= DISC_MIN]
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError):
        return []
    # ("gta" in the name first, then the biggest: the other zips are other games)
    return sorted(discs, key=lambda disc: ("gta" in disc[0].lower(), disc[1]), reverse=True)


def zip_updates(path):
    """Title Update 8 inside a zip: (member name, size), or None."""
    try:
        with zipfile.ZipFile(path) as archive:
            found = [(info.filename, info.file_size) for info in archive.infolist()
                     if not info.is_dir()
                     and (base_name(info.filename).upper().startswith("TU_")
                          or info.file_size == UPDATE_SIZE)]
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError):
        return None
    if not found:
        return None
    found.sort(key=lambda member: (member[1] == UPDATE_SIZE, member[1]), reverse=True)
    return found[0]


def find_update():
    """Title Update 8 on this computer, from a file or from inside a zip."""
    # (a zip called TU_8.zip is not the update: the update is the file inside it)
    loose = [path for path in search([UPDATE_NAME.lower(), "tu_*.bin", "tu_*"])
             if not path.lower().endswith((".zip", ".7z", ".rar"))]
    found = pick(loose, UPDATE_SIZE, UPDATE_NAME)
    if found:
        return found
    for path in search(["*.zip"]):
        member = zip_updates(path)
        if not member:
            continue
        print(f"Found Title Update 8 in a zip: {os.path.basename(path)}")
        try:
            return unpack(path, member[0], member[1])
        except Problem as problem:
            print(f"Could not unzip it: {problem}")
    return None


def fetch_update():
    """Gets Title Update 8 from the web when the player does not have it: the
    zip holds all four regions, and the USA file goes into game-files/. Returns
    its path, or None when it cannot (no connection, or not the right file)."""
    target = os.path.join(FILES, UPDATE_NAME)
    try:
        if os.path.isfile(target) and os.path.getsize(target) == UPDATE_SIZE:
            return target
    except OSError:
        pass
    os.makedirs(FILES, exist_ok=True)
    archive_part = os.path.join(FILES, "TU8.zip.part")
    out_part = target + ".part"
    print("Title Update 8 is not on this computer. Getting it now (about 14 MB, once)...")
    try:
        with urllib.request.urlopen(UPDATE_URL, timeout=60) as response:
            total = int(response.headers.get("content-length") or 0)
            done, step = 0, -1
            with open(archive_part, "wb") as out:
                while True:
                    chunk = response.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total:
                        now = done * 10 // total
                        if now != step:
                            step = now
                            print(f"  {min(now * 10, 100)}%")
        with zipfile.ZipFile(archive_part) as archive:
            members = [info for info in archive.infolist()
                       if not info.is_dir()
                       and base_name(info.filename).upper().startswith("TU_1A581VI")
                       and info.file_size == UPDATE_SIZE]
            if not members:
                print("That zip does not hold the USA Title Update 8. Using no update.")
                return None
            member = next((info for info in members
                           if base_name(info.filename) == UPDATE_NAME), members[0])
            with archive.open(member) as source, open(out_part, "wb") as out:
                shutil.copyfileobj(source, out)
        if os.path.getsize(out_part) != UPDATE_SIZE:
            print("The Title Update 8 download was incomplete. Trying without it.")
            return None
        with open(out_part, "rb") as handle:
            digest = hashlib.md5(handle.read()).hexdigest()
        if UPDATE_MD5 and digest != UPDATE_MD5:
            print(f"The downloaded Title Update 8 is not the expected file (MD5 {digest}).")
            return None
        os.replace(out_part, target)
        print(f"Title Update 8 saved: {target}")
        return target
    except (urllib.error.URLError, OSError, zipfile.BadZipFile, zlib.error, ValueError) as error:
        print(f"Could not get Title Update 8 ({error}). It still works from a file you keep yourself.")
        return None
    finally:
        discard(archive_part)
        discard(out_part)


def find_source():
    """find_disc(), or a disc image still inside a .zip when that is the best
    one ('zip' as its kind: ready_disc() takes it out first)."""
    disc, kind = find_disc()
    best = None
    if disc:
        try:
            size = os.path.getsize(disc)
        except OSError:
            size = 0
        best = ((4 if kind == "gta4" else 1 if kind == "other" else 2, size), disc, kind)
    for path in search(["*.zip"]):
        discs = zip_discs(path)
        if not discs:
            continue
        member, size = discs[0]
        # (a zip with "gta" in its name is most likely the game; a known disc
        # image still wins over a zip, and a zip wins over another Xbox 360 disc)
        rank = (3 if "gta" in (member + path).lower() else 2, size)
        if best is None or rank > best[0]:
            best = (rank, path, "zip")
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


def unpack(zip_path, member, size):
    """Writes one file out of a zip into game-files/ and returns its path. The
    zip is left as it is. Raises Problem when it cannot."""
    target = os.path.join(FILES, safe_name(member))
    try:
        if os.path.isfile(target) and os.path.getsize(target) == size:
            print(f"Already unzipped: {target}")
            return target
    except OSError:
        pass
    os.makedirs(FILES, exist_ok=True)
    try:
        free = shutil.disk_usage(FILES).free
    except OSError:
        free = size + ZIP_HEADROOM
    if free < size + ZIP_HEADROOM:
        raise Problem(f"Not enough free space to unzip {base_name(member)}.\n\n"
                      f"It needs about {size_text(size)} free in:\n  {FILES}\n"
                      f"Free there now: {size_text(free)}.\n\n"
                      "Empty the Recycle Bin or the Trash, or move the game folder to a drive with "
                      "more space, then run this again. Your zip stays as it is.")
    part = target + ".part"
    print(f"Unzipping {base_name(member)} ({size_text(size)}) into game-files. The zip stays as it is.")
    done = last = 0
    try:
        with zipfile.ZipFile(zip_path) as archive:
            info = archive.getinfo(member)
            if info.flag_bits & 0x1:
                raise Problem("That zip has a password. Unzip it yourself, then run this again.")
            with archive.open(info) as source, open(part, "wb") as out:
                while True:
                    chunk = source.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    step = done * 10 // max(size, 1)
                    if step != last:
                        last = step
                        print(f"  {min(step * 10, 100)}%")
        written = os.path.getsize(part)
        if written != size:
            raise Problem(f"The zip holds a {base_name(member)} of {written:,} bytes, not "
                          f"{size:,}. Unzip it with 7-Zip and use the .iso it gives.")
        os.replace(part, target)
    except Problem:
        discard(part)
        raise
    except (zipfile.BadZipFile, zlib.error, KeyError) as error:
        discard(part)
        raise Problem(f"The zip is damaged: {error}.\n\nDownload it again, then run this again.") from error
    except RuntimeError as error:  # (a password, or a method this Python cannot read)
        discard(part)
        raise Problem(f"The zip cannot be read: {error}.\n\nUnzip it with 7-Zip, then run this again.") from error
    except OSError as error:
        discard(part)
        raise Problem(f"Could not unzip {base_name(member)}: {error}.\n\n"
                      "Free some space or move the game folder to another drive, then run this "
                      "again.") from error
    print(f"Unzipped: {target}")
    print("You can keep the zip, or delete it: the game uses the file above.")
    return target


def unzip_disc(zip_path):
    """(disc image, its kind): takes the disc image out of a zip into
    game-files/, where the game can read it."""
    discs = zip_discs(zip_path)
    if not discs:
        raise Problem(f"{os.path.basename(zip_path)} does not hold an Xbox 360 disc image.\n\n"
                      "A zip that works holds the GTA IV .iso file itself (about 7.3 GB), not a "
                      "folder of files taken out of the disc.")
    member, size = discs[0]
    print(f"Found the disc image in a zip: {os.path.basename(zip_path)}")
    target = unpack(zip_path, member, size)
    kind = inspect(target)
    if kind == "other":
        raise Problem(f"{base_name(member)} is an Xbox 360 disc, but not GTA IV.\n\n"
                      f"It came out of {os.path.basename(zip_path)} and is here now:\n  {target}\n"
                      "Use your GTA IV Xbox 360 disc image; any region works.")
    return target, kind


def ready_disc(disc, kind):
    """(disc image, kind): one that is still inside a zip comes out first."""
    return unzip_disc(disc) if kind == "zip" else (disc, kind)


def near_misses():
    """Why no disc was found: the big files that were looked at, and what is
    wrong with each. The message names them, so a person can act on it."""
    lines = []
    for path in scan():
        low = path.lower()
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if low.endswith((".iso", ".img")):
            if size < DISC_MIN:
                lines.append(f"{os.path.basename(path)} is {size_text(size)}: too small for a game disc")
        elif low.endswith(".zip") and size >= DISC_MIN // 8:
            if zip_discs(path):
                continue  # (that one can be used: it is not a near miss)
            if size < DISC_MIN // 4:
                lines.append(f"{os.path.basename(path)} ({size_text(size)}) holds no disc image")
            else:
                lines.append(f"{os.path.basename(path)} ({size_text(size)}) holds no .iso of "
                             f"{size_text(DISC_MIN)} or more, or the zip is damaged")
    return lines[:4]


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


def mod_files():
    """The mods: (path relative to the folder, size). The folder's own notes
    are not mods."""
    found = []
    for base, dirs, names in os.walk(MODS, onerror=lambda _e: None):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            if name.startswith("."):
                continue
            if name.upper().startswith("PUT YOUR") and name.lower().endswith(".txt"):
                continue
            full = os.path.join(base, name)
            try:
                found.append((os.path.relpath(full, MODS).replace(os.sep, "/"), os.path.getsize(full)))
            except OSError:
                continue
    return found


def mods_summary():
    """(files, bytes, problems): what the game will use, and what cannot work."""
    files = mod_files()
    total = sum(size for _name, size in files)
    problems = []
    bad = [name for name, _size in files if name.lower().endswith(BAD_EXT)]
    if bad:
        problems.append(f"{len(bad)} file(s) cannot work in a browser (scripts and .asi plugins): "
                        + ", ".join(bad[:3]))
    if total > MODS_MAX:
        problems.append(f"the mods add up to {total / 1e6:.0f} MB, but only {MODS_MAX >> 20} MB is "
                        "loaded: take some out")
    return files, total, problems


def build_has_mods():
    """Does this install's game build read the mods folder? The mount is
    recent: older builds start without it, and the folder is ignored."""
    build = os.path.join(ROOT, "web", "build", "link")
    for name in ("gta4.wasm", "gta4.js"):
        try:
            with open(os.path.join(build, name), "rb") as f:
                if b"/mods/list" in f.read():
                    return True
        except OSError:
            continue
    return False


def mods_size(total):
    """'4.2 MB' or '820 KB', for the mods line."""
    return f"{total / 1e6:.1f} MB" if total >= 1e6 else f"{total / 1024:.0f} KB"


def mods_count(n):
    return f"{n} file" if n == 1 else f"{n} files"


def show_mods():
    """play.py --mods: everything the game will use, then stop."""
    files, total, problems = mods_summary()
    print(f"Mods in {MODS}:")
    if not files:
        print("  none")
        print("\nPut mod files here with the paths they have in the game, for example")
        print("  common/data/handling.dat")
        return
    for name, size in files:
        print(f"  {size:>12,}  {name}")
    print(f"\n{mods_count(len(files))}, {mods_size(total)}")
    if not build_has_mods():
        print("\nNote: this build does not load mods yet. The folder stays ready for the next one.")
        return
    for problem in problems:
        print("\nWarning: " + problem)
    print("\nStart the game again after you add or remove a mod.")


def port_open():
    """Is the game's server already running on this computer?"""
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main():
    sys.stdout.reconfigure(line_buffering=True)
    if "--mods" in sys.argv[1:]:
        show_mods()
        return
    already = port_open()
    start_log(rotate=not already)
    lan = os.environ.get("GTA4_WEB_LAN") == "1"
    if sys.version_info < (3, 8):
        stop("Python 3.8 or newer is needed (python.org).")
    if len(sys.argv) > 1:
        disc = sys.argv[1]
        if disc.lower().endswith((".7z", ".rar")):
            stop("That is a .7z or .rar file. Unzip it with 7-Zip first (right-click it, then "
                 "Extract Here), then run Play GTA IV again.\n\n"
                 "This launcher takes an .iso, or a .zip that holds it, as it is.")
        kind = "zip" if disc.lower().endswith(".zip") else inspect(disc)
    else:
        print("Looking for your GTA IV disc image...")
        disc, kind = find_source()
    if len(sys.argv) > 2:
        update = sys.argv[2]
    else:
        print("Looking for Title Update 8...")
        update = find_update() or fetch_update()
    if not disc or not os.path.isfile(disc):
        seen = near_misses()
        what = ("What was looked at, and why it did not work:\n"
                + "\n".join("  - " + line for line in seen) + "\n\n") if seen else ""
        stop("No disc image found on this computer.\n\n"
             + what
             + "The launcher looked in your Downloads, Desktop, Documents and Movies folders, in\n"
             f"  {FILES}\n"
             "and in every folder on every drive it can read, and in the folder Chrome saves "
             "downloads to. This look can miss a file only if it is on a drive that is not "
             "connected, inside a .7z or .rar, or still downloading (its name ends in "
             ".crdownload: let it finish first).\n\n"
             "Your GTA IV Xbox 360 disc image can stay in any folder: nothing has to be moved. "
             "It can be an .iso or .img file, or a .zip that holds one (the launcher unzips it, "
             "and the zip stays as it is). Any region works (USA, Europe, Australia, Japan). "
             "It must be the Xbox 360 disc, not PC or PS3.")
    try:
        disc, kind = ready_disc(disc, kind)
    except Problem as problem:
        stop(str(problem))
    if kind == "other":
        stop(f"{os.path.basename(disc)} is an Xbox 360 disc, but not GTA IV.\n\n"
             "Use your GTA IV Xbox 360 disc image; any region works.")
    if kind == "unknown":
        print(f"Warning: {os.path.basename(disc)} does not look like an Xbox 360 disc image. "
              "Trying it anyway.")
    if not update or not os.path.isfile(update):
        stop("No Title Update 8 found.\n\n"
             "The launcher tried to get it from the web and could not. Check the internet "
             "connection, then run this again: it does this step alone.\n\n"
             f"The USA disc needs {UPDATE_NAME}\n"
             f"({UPDATE_SIZE:,} bytes). A PAL or Japanese disc uses its own Title Update 8 file.\n\n"
             "To do it by hand, the steps are on the site's Help page:\n"
             "  https://gta-iv-on-the-web-2rfosg.freebuff.site/#title-update")
    disc, note = adopt(disc)
    if note:
        print(note)
    if os.path.getsize(update) != UPDATE_SIZE:
        print(f"Warning: {os.path.basename(update)} is {os.path.getsize(update):,} bytes; Title Update 8 is "
              f"{UPDATE_SIZE:,}.")
    if port_open():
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
    files, total, problems = mods_summary()
    supported = build_has_mods()
    mods = f"{mods_count(len(files))}, {mods_size(total)}" if files else "none"
    if files and not supported:
        mods += " (this build does not load mods yet)"
    print(f"\nDisc:          {disc}\nTitle Update:  {update}\nMods:          {mods} (in {MODS})\n")
    if supported:
        for problem in problems:
            print("Warning: " + problem)
    if lan:
        print("Wi-Fi mode: the server prints the addresses to open below.")
    else:
        print(f"GTA IV is at http://localhost:{PORT}/ - open it in Chrome or Edge.")
        print(f"Something wrong? Open http://localhost:{PORT}/report and press Copy.")
    print("The first start installs the game into the browser (a few minutes). Keep this window open while you "
          "play; close it to stop.\n")
    server = subprocess.Popen([sys.executable, "-I", serve, site, disc, update, key, str(PORT)])

    # (two double-clicks at once: the second server finds the port taken and
    # stops. Its window should say the game is already running, not a traceback.)
    for _ in range(30):
        if port_open() or server.poll() is not None:
            break
        time.sleep(0.1)
    if server.poll() is not None and port_open():
        print(f"Already running: opening http://localhost:{PORT}/")
        webbrowser.open(f"http://localhost:{PORT}/")
        return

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
