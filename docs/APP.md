# Mechdraw as a Mac application

`Mechdraw.app` is the same program as the web page, in a window of its own. It needs no browser, no terminal, no Python and no internet. Only the AI functions go online, and only when you start them or have switched them on: the AI review, the [rebuild test](REBUILD.md) and the [chat](CHAT.md).

## Install

1. Download `Mechdraw-<version>-apple-silicon.dmg` from the [latest release](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/releases/latest).
2. Open it and drag Mechdraw to Applications.
3. Start it like any other application.

It needs a Mac with an Apple processor and macOS 14 or later, and takes about 650 MB. For an Intel Mac you can build it yourself, see below, or use the web page.

**The first start is blocked by macOS**, because Mechdraw is not signed with an Apple developer certificate. Close the message, open System Settings, Privacy & Security, and
press Open Anyway next to the line about Mechdraw. This is asked once. To avoid it, the application would have to be signed and notarized with a paid Apple Developer account.

The licences of everything inside are in the folder Licences of the disk image, and [here](../packaging/licences/README.md).

## What is different from the web page

- The start page lists everything that you have drawn. Nothing is deleted after a week: you delete a drawing with the × on its picture.
- Downloads ask where the file shall go.
- Quitting asks first when something is still being drawn or a change is not saved. Quitting ends a drawing that is being made.

| What | Where |
| --- | --- |
| Your drawings | `~/Library/Application Support/Mechdraw/data` |
| Log | `~/Library/Logs/Mechdraw.log` |
| Compiled code, can be deleted at any time | `~/Library/Caches/Mechdraw` |
| API keys that you let it remember | the same file as for the web page, see [`AI_REVIEW.md`](AI_REVIEW.md) |

Drawings made on the web page stay in the `data/` folder of the repository and are not in the list of the application. To remove Mechdraw, delete the application and these folders.

Claude Code and Codex work with the application too, inside the window (see [`CHAT.md`](CHAT.md)) or in a terminal. For a terminal the page shows the command. It starts in `~/Library/Application Support/Mechdraw`, where the guide, the skill and a
`.venv/bin/python` lie, which is the Python inside the application.

## Build

```bash
python packaging/build_mac.py          # needs uv and the command line tools of Xcode; writes dist/Mechdraw.app and the disk image
```

The first build downloads Python and the packages. It has to run on a Mac with the processor that the application is for.

Then test what was built. This opens the window, draws an example, saves a PDF and writes pictures and `report.json` to the folder:

```bash
MECHDRAW_HOME=/tmp/mechdraw-test dist/Mechdraw.app/Contents/MacOS/Mechdraw --check /tmp/mechdraw-check
```

`MECHDRAW_HOME` keeps the test away from your own drawings. It does not use what you have chosen in the application either, so no AI is asked. The exit code is 0 when everything worked.

| File | Purpose |
| --- | --- |
| `mechdraw/desktop.py` | The window and the server in one process, the folder of the person, saving, quitting, `--check` |
| `packaging/build_mac.py` | Puts Python, the packages and the sources together, signs them for this computer and makes the disk image |
| `packaging/launcher.c` | The program that macOS starts. It runs Python in its own process, so that the Dock shows Mechdraw |
| `packaging/licences/` | The licence texts that the packages do not carry themselves, and a list of what is under which licence |
| `packaging/requirements.lock` | Exact versions with checksums. After a change of `requirements.txt`, run the command at the top of `packaging/requirements.txt` |
| `packaging/icon.svg`, `icon-small.svg` | The icon, and a bolder one for 16 and 32 points. `icon.py` makes the Mac icon of them at every build |

To try the window without a build: `pip install -r packaging/requirements.txt`, then `python -m mechdraw.desktop`.

Rules for changes: nothing may write into the application while it runs, because that breaks its signature. Everything of the person goes to `home()` in `desktop.py`. The page may not rely on the
window: everything has to work in a browser as well (`S.meta.app` in `app.js` says where it runs).

## Publish a release

1. Raise `__version__` in `mechdraw/__init__.py`, build, and run the test above with the application from the disk image.
2. The build stops when a library has no licence text. When Open CASCADE (`cadquery-ocp-novtk`) or GEOS (`shapely`) has a new version, change
   [`packaging/licences/README.md`](../packaging/licences/README.md) too.
3. Put the sources that are named there into `Mechdraw-<version>-library-sources.zip`. The LGPL asks for them next to the download.
4. Make a release on GitHub with the tag `v<version>`, and attach the disk image and the sources.

## Windows

There is no Windows application yet. On Windows, `Start-Windows.bat` opens the web page. `desktop.py` is written for both, but has only been tested on a Mac, and a Windows build needs a script of its own.
