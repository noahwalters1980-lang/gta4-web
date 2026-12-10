#!/bin/bash
# GTA IV on the Web
# One double-click. Downloads the build, unpacks it to your Desktop, finds
# your own GTA IV disc image and Title Update 8, then opens the game.
set -u
BASE="{{BASE}}"
DEST="$HOME/Desktop/GTA IV on the Web"
TU_NAME=TU_1A581VI_000000K000000.0000000000205
TU_SIZE=3715072

pause() { printf '\nPress Return to close this window. '; read -r _ || true; }
fail() { printf '\n%s\n' "$*"; pause; exit 1; }

printf '\n  GTA IV on the Web\n  =================\n\n'

# Python 3 runs the small local server the game page needs.
PY=$(command -v python3 2>/dev/null || true)
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
  if xcode-select -p >/dev/null 2>&1; then
    open "https://www.python.org/downloads/macos/" 2>/dev/null || true
    fail "Python 3 is needed once, and this Mac does not have it yet.
I opened python.org in your browser. Install Python 3, then open this file again."
  fi
  xcode-select --install >/dev/null 2>&1 || true
  fail "macOS needs one more piece before the game can run: Python 3.
I opened Apple's installer. Click Install, wait for it to finish, then open this file again."
fi

EXISTING=0
if [ -f "$DEST/web/build/link/gta4.wasm" ] && [ -f "$DEST/play.py" ]; then
  EXISTING=1
  printf 'The game is already on this Mac:\n  %s\n' "$DEST"
fi
if [ "$EXISTING" -eq 1 ]; then
  printf 'It is updated with the newest files. Your game-files folder is kept.\n'
fi
{
  TMP=$(mktemp -d "${TMPDIR:-/tmp}/gta4web.XXXXXX") || fail "Cannot make a temporary folder."
  ZIP="$TMP/gta4-web.zip"
  printf 'Downloading the game (about 35 MB)...\n\n'
  curl -L --fail --retry 3 --progress-bar -o "$ZIP" "$BASE/download" || {
    rm -rf "$TMP"
    fail "The download failed. Check your connection, then open this file again."
  }
  SIZE=$(stat -f%z "$ZIP" 2>/dev/null || stat -c%s "$ZIP" 2>/dev/null || echo 0)
  [ "$SIZE" -gt 20000000 ] || { rm -rf "$TMP"; fail "The download stopped early. Open this file again."; }

  printf '\nUnpacking...\n'
  mkdir -p "$TMP/unzip"
  if command -v ditto >/dev/null 2>&1; then
    ditto -x -k "$ZIP" "$TMP/unzip" || { rm -rf "$TMP"; fail "The download could not be unpacked."; }
  else
    unzip -q "$ZIP" -d "$TMP/unzip" || { rm -rf "$TMP"; fail "The download could not be unpacked."; }
  fi
  SRC=$(dirname "$(find "$TMP/unzip" -maxdepth 2 -type f -name play.py 2>/dev/null | head -n 1)")
  if [ ! -f "$SRC/web/build/link/gta4.wasm" ]; then
    rm -rf "$TMP"
    fail "The download is incomplete. Open this file again."
  fi

  mkdir -p "$(dirname "$DEST")"
  if [ "$EXISTING" -eq 1 ]; then
    # (the new files over the old ones; game-files is left exactly as it is)
    ditto "$SRC" "$DEST" || { rm -rf "$TMP"; fail "Could not update the game on your Desktop."; }
    rm -rf "$DEST/game-files/PUT YOUR GAME FILES HERE.txt" 2>/dev/null || true
  else
    mv "$SRC" "$DEST" || { rm -rf "$TMP"; fail "Could not save the game to your Desktop."; }
  fi
  # (a script from the internet is quarantined: the game's own files are fine)
  xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
  rm -rf "$TMP"
  printf 'Saved to: %s\n' "$DEST"
}

# Your own game files: looked for where people normally keep them.
mkdir -p "$DEST/game-files"
printf '\nLooking for your GTA IV files...\n'
FOUND_ISO=$(find "$HOME/Downloads" "$HOME/Desktop" "$HOME/Documents" "$HOME/Movies" \
  -maxdepth 2 -type f -name '*.iso' -size +6000000000c 2>/dev/null | head -n 1)
FOUND_ZIP=$(find "$HOME/Downloads" "$HOME/Desktop" "$HOME/Documents" "$HOME/Movies" \
  -maxdepth 2 -type f -name '*.zip' -size +6000000000c 2>/dev/null | head -n 1)
if [ -n "$FOUND_ISO" ]; then
  # (no copy: the game reads the image where it already is, so no 8 GB duplicate)
  printf 'Disc image:    %s\n' "$FOUND_ISO"
elif [ -n "$FOUND_ZIP" ]; then
  # (a 7.8 GB disc barely compresses, so its zip is big too; the launcher unzips it)
  printf 'Disc image:    %s (a zip: the launcher unzips it)\n' "$FOUND_ZIP"
else
  printf 'Disc image:    not found by name yet: keep it in any folder (the launcher searches everywhere)\n'
fi

FOUND_TU=$(find "$HOME/Downloads" "$HOME/Desktop" "$HOME/Documents" "$HOME/Movies" \
  -maxdepth 2 -type f -iname "$TU_NAME" -size "${TU_SIZE}c" 2>/dev/null | head -n 1)
if [ -n "$FOUND_TU" ]; then
  cp -f "$FOUND_TU" "$DEST/game-files/" && printf 'Title Update:  %s\n' "$FOUND_TU"
else
  printf 'Title Update:  not found by name yet: keep it in any folder\n'
fi
if { [ -z "$FOUND_ISO" ] && [ -z "$FOUND_ZIP" ]; } || [ -z "$FOUND_TU" ]; then
  printf '\nIf the game asks for them, put these two files in:\n  %s\n' "$DEST/game-files"
fi

# The website's Play button: a small helper that starts the game for you.
printf '\nSetting up the Play button on the website...\n'
rm -f "$DEST/bridge.py"
if curl -L --fail --retry 3 -s -o "$DEST/bridge.py" "$BASE/install/bridge.py"; then
  if "$PY" "$DEST/bridge.py" --install; then
    printf 'Ready.\n'
  else
    printf 'The helper did not start. The site will still show the download.\n'
  fi
else
  printf 'Could not set up the Play button. You can still use Play GTA IV in the folder.\n'
fi

printf '\nOpening the game. The first start installs it: a few minutes.\n\n'
# (the game runs in Chrome or Edge: open one of them when it is installed)
OPENED=0
for APP in "Google Chrome" "Microsoft Edge"; do
  if open -Ra "$APP" >/dev/null 2>&1 && open -a "$APP" "$BASE/#play" 2>/dev/null; then
    OPENED=1
    break
  fi
done
if [ "$OPENED" -eq 0 ]; then
  open "$BASE/#play" 2>/dev/null || true
fi
sleep 1
