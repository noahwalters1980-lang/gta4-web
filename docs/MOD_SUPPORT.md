# Mods in GTA IV on the Web

> **Not in the current release.** The web build published so far has no mods mount: the
> files are ready in `game-files/mods`, and the launcher lists them, but the game ignores
> them. Everything below is how it works once the game code is built with
> `rex_web_mount_mods`.

## What works

A mod here is a **file that replaces a game file**. Put it in `game-files/mods`
next to the launcher, with the same path it has in the installed game:

```
GTA IV on the Web/
├── play.py
├── game-files/
│   ├── mods/                  # your mods (the game fetches these)
│   │   └── common/data/handling.dat
│   └── ...
└── web/
```

`common/data/handling.dat` then replaces the installed game's file. Files under
`xbox360/`, `common/`, `pc/` and so on work the same way.

Use the **Xbox 360** format: this build plays the Xbox 360 disc, not the PC
edition. Some PC data files are text and work as they are; textures and models
from the PC version (`wtd`/`wdr` from `wtx`-style mods) do not.

Start the game again after you add, change or remove a file. The game's own file
is never changed: the mod is mounted over it, so taking the file out of the
folder (or renaming the folder) gives you the original back.

## How it works

1. The game asks the local server for the list of files in `game-files/mods`
   (`GET /mods/list`) when it starts.
2. It mounts the folder as a read-only file system that reads each file from
   `GET /mods/file/<path>` (`rex_web_mount_mods`, `web/web_startup.cpp`). The
   first 1 MB of each file is read when the folder is mounted; the rest is read
   when the game needs it.
3. The guest's `game:\<path>` and `d:\<path>` are pointed at the mounted file
   through the runtime's symbolic links (`VirtualFileSystem::RegisterSymbolicLink`),
   and so are the folder forms the game's own mounts can produce
   (`common:\data\handling.dat` for `common/data/handling.dat`). The installed
   file is left as it is.

The server sends the list and the files, and nothing else: mods are read-only,
hidden files are skipped, and all of them together are capped at 256 MB
(`web/scripts/serve.py`).

## What does not work

- **Script mods** (SCO, `.lua`, `.cs`) and **`.asi` plugins**: the web build has
  no native plugin loader, and the game's scripts are compiled into the build.
- **`.img` / `.rpf` archive mods**: the install is unpacked, so a modified
  archive has nothing to replace.
- **Replacing a file that is not in the install**: it is mounted, but the game
  never asks for it.

## If a mod does not show up

- Check the path: it must match the game's folder exactly
  (`common/data/handling.dat`, not `handling.dat`).
- Look at the page's log (the `Log` button, or `?log` in the address): the game
  says `mods: N file(s) replace the installed game's` when it mounted them.
- Remove the mod and start again: if the game works, the mod is the cause.
