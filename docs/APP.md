# Mechdraw as an application

The applications for Mac and Windows are the same program as the web page, in a window of their own. They need no browser, no terminal, no Python and no internet. Only the AI functions
go online, and only when you start them or have switched them on: the AI review, the [rebuild test](REBUILD.md) and the [chat](CHAT.md).

Both are on the page of the [latest release](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/releases/latest). The one for Windows takes about 530 MB, the one for the Mac 630 MB.

## Install on Windows

1. Download `Mechdraw-<version>-windows.exe` and open it.
2. Click through the setup. It asks for no administrator, because it installs Mechdraw only for you.
3. After that you find Mechdraw in the Start menu.

It needs Windows 11, or Windows 10 from version 1809 on (64-bit). A PC with an ARM processor needs Windows 11.

**Windows warns you**, because the file is not signed with a paid certificate:

- Your browser may say that the file is not commonly downloaded. Keep it. In Edge: the three dots next to the file, *Keep*, *Show more*, *Keep anyway*.
- When you open it, a blue window says "Windows protected your PC". Choose *More info*, then *Run anyway*. This is asked once.
- *Smart App Control* of Windows 11 (Windows Security, *App & browser control*) blocks such programs without a choice where it is switched on. It has no exception for a single program.
- Windows in *S mode* runs only programs from the Microsoft Store. Microsoft says [how to leave that mode](https://support.microsoft.com/topic/4f56d9be-99ec-6983-119f-031bfb28a307), and that there is no way back.

The window shows the page with WebView2 of Microsoft. It belongs to Windows 11, and Windows 10 gets it with an update. If it is missing, Mechdraw says so and opens the page where you can download it.

For a new version, close Mechdraw and open the new setup. Your drawings stay.

## Install on a Mac

1. Download `Mechdraw-<version>-apple-silicon.dmg`.
2. Open it and drag Mechdraw to Applications.
3. Start it like any other application.

It needs a Mac with an Apple processor and macOS 14 or later. For an Intel Mac you can build it yourself, see below, or use the web page.

**The first start is blocked by macOS**, because Mechdraw is not signed with an Apple developer certificate. Close the message, open System Settings, Privacy & Security, and
press Open Anyway next to the line about Mechdraw. This is asked once. To avoid it, the application would have to be signed and notarized with a paid Apple Developer account.

## What is different from the web page

- The start page lists everything that you have drawn. Nothing is deleted after a week: you delete a drawing with the × on its picture.
- Downloads ask where the file shall go.
- Quitting asks first when something is still being drawn or a change is not saved. Quitting ends a drawing that is being made.

| What | On a Mac | On Windows |
| --- | --- | --- |
| Your drawings | `~/Library/Application Support/Mechdraw/data` | `%LOCALAPPDATA%\Mechdraw\data` |
| Log | `~/Library/Logs/Mechdraw.log` | `%LOCALAPPDATA%\Mechdraw\mechdraw.log` |
| Compiled code, can be deleted at any time | `~/Library/Caches/Mechdraw` | `%LOCALAPPDATA%\Mechdraw\cache` |
| API keys that you let it remember | the same file as for the web page, see [`AI_REVIEW.md`](AI_REVIEW.md) | the same |

Drawings made on the web page stay in the `data/` folder of the repository and are not in the list of the application.

**To remove Mechdraw:** on a Mac delete the application, on Windows open Settings, *Apps*, *Installed apps*, and uninstall it. Your drawings stay until you delete the folder `Mechdraw` from the table.

Claude Code and Codex work with the application too, inside the window (see [`CHAT.md`](CHAT.md)) or in a terminal. For a terminal the page shows the command. It starts in the folder
`Mechdraw` from the table, where the guide, the skill and a `.venv` lie. The Python in it is the one of the application.

The licences of everything inside are in the application, in the folder Licences of the disk image, and [here](../packaging/licences/README.md).

## Build

Each application is built on its own system.

```bash
python packaging/build_mac.py          # needs uv and the command line tools of Xcode; writes dist/Mechdraw.app and the disk image
python packaging/build_windows.py      # needs uv, the C++ compiler of Visual Studio and Inno Setup 6; writes dist\Mechdraw and its installer
```

The first build downloads Python and the packages. On a Mac it is for Macs with the same processor.

Without a PC: GitHub builds the application for Windows after every change ([`windows.yml`](../.github/workflows/windows.yml)), asks Microsoft Defender about it, installs it on Windows 11, Windows Server
2022 and 2025, and uses it as a person would. The installer is on the page of each run, under *Artifacts*, next to the pictures that were taken.

Then test what was built. This opens the window, draws an example, saves a PDF and writes pictures and `report.json` to the folder:

```bash
MECHDRAW_HOME=/tmp/mechdraw-test dist/Mechdraw.app/Contents/MacOS/Mechdraw --check /tmp/mechdraw-check
```

On Windows it is `dist\Mechdraw\Mechdraw.exe --check FOLDER`, with `MECHDRAW_HOME` set before. `MECHDRAW_HOME` keeps the test away from your own drawings. It does not use what you have chosen in the
application either, so no AI is asked. The exit code is 0 when everything worked.

| File | Purpose |
| --- | --- |
| `mechdraw/desktop.py` | The window and the server in one process, the folder of the person, saving, quitting, `--check` |
| `mechdraw/windows.py` | What only Windows needs: one Mechdraw at a time, the place of the window, a message when WebView2 is missing |
| `packaging/build_mac.py` | Puts Python, the packages and the sources together, signs them for this computer and makes the disk image |
| `packaging/build_windows.py`, `windows.iss` | The same for Windows, and the installer |
| `packaging/try_windows.py` | Clicks through the installer, uses the application and removes it, with pictures of every step. Not for a PC with a Mechdraw that you use |
| `packaging/launcher.c`, `launcher_windows.c` | The program that the system starts. It runs Python in its own process, so that the Dock or the taskbar shows Mechdraw |
| `packaging/licences/` | The licence texts that the packages do not carry themselves, and a list of what is under which licence |
| `packaging/requirements.lock` | Exact versions with checksums, for both. After a change of `requirements.txt`, run the command at the top of `packaging/requirements.txt` |
| `packaging/icon.svg`, `icon-small.svg` | The icon, and a bolder one for small sizes. `icon.py` makes the Mac icon of them at every build. After a change make `icon.ico` for Windows too, on a Mac: `python packaging/icon.py packaging/icon.ico` |

To try the window without a build: `pip install -r packaging/requirements.txt`, then `python -m mechdraw.desktop`.

Rules for changes: nothing may write into the application while it runs. On a Mac that breaks its signature. Everything of the person goes to `home()` in `desktop.py`. The page may not rely on the
window: everything has to work in a browser as well (`S.meta.app` in `app.js` says where it runs).

## Publish a release

1. Raise `__version__` in `mechdraw/__init__.py` and push it. Take the installer for Windows from the run of that commit on GitHub, when all of its steps are green. The log of the build shows its SHA-256.
2. Build the Mac application from the same commit, and run the test above with the application from the disk image.
3. A build stops when a library has no licence text. When Open CASCADE (`cadquery-ocp-novtk`) or GEOS (`shapely`) has a new version, change
   [`packaging/licences/README.md`](../packaging/licences/README.md) too.
4. Put the sources that are named there into `Mechdraw-<version>-library-sources.zip`. The LGPL asks for them next to the download.
5. Make a release on GitHub with the tag `v<version>`, and attach the installer, the disk image and the sources.
