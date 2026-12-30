"""Builds dist/Mechdraw.app and a disk image of it, on a Mac and for Macs with the same kind of processor.

    python packaging/build_mac.py            needs uv (https://docs.astral.sh/uv) and the command line tools of Xcode

The application holds a complete Python of its own, the packages of requirements.lock and the sources as they are, so it draws exactly what the sources draw:
Mechdraw.app/Contents/MacOS/Mechdraw          the program, see launcher.c
                     Resources/python         Python with all packages
                     Resources/app            mechdraw, examples, docs and the skill
                     Resources/licences       the licences of all of that, see packaging/licences
Nothing writes into it when it runs. See docs/APP.md.
"""
from __future__ import annotations

import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYTHON = "3.13.18"
SOURCES = ("mechdraw", "examples", "docs", ".claude/skills", "AGENTS.md", "CLAUDE.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt")
# What the application does not need: of the packages, and of Python for a Mac
UNUSED = ("pip", "pip-*", "numba/tests", "numba/cuda/tests", "llvmlite/tests", "shapely/tests", "numpy/*/tests", "numpy/tests", "bin", "reportlab/fonts/DarkGarden*")
SPARE = ("lib/python3.13/test", "lib/python3.13/idlelib", "lib/python3.13/tkinter", "lib/python3.13/turtledemo", "lib/python3.13/turtle.py", "lib/python3.13/ensurepip",
         "lib/python3.13/lib-dynload/_tkinter*", "lib/python3.13/config-*", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*", "lib/libtcl*", "lib/libpython*.tbd*",
         "lib/pkgconfig", "include", "share", "bin/idle*", "bin/pip*", "bin/pydoc*", "bin/python*-config", "lib/python3.13/site-packages/webview/lib",
         *(f"lib/python3.13/site-packages/{p}" for p in UNUSED))
# Packages that come without the text of their licence, and the libraries that OCP brings along besides Open CASCADE. What is new here needs its text in packaging/licences first
BARE = {"cadquery_ocp_novtk", "cadquery_ocp_proxy", "proxy_tools", "pyobjc_core", "pyobjc_framework_security", "pyobjc_framework_uniformtypeidentifiers"}
KERNEL = {"Iex", "IlmThread", "Imath", "Lerc", "OpenEXR", "OpenEXRCore", "c++", "deflate", "freeimage", "freetype", "jpeg", "jpegxr", "jxrglue", "lcms2", "lzma", "openjp2", "openjph",
          "png16", "raw", "sharpyuv", "tiff", "webp", "webpmux", "z", "zstd"}
START = '''"""Runs at every start of this Python: it must not write into the application, because that would break its signature."""
import os
import sys

sys.dont_write_bytecode = True
os.environ.setdefault("NUMBA_CACHE_DIR", os.path.expanduser("~/Library/Caches/Mechdraw/numba"))
'''


def run(*cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], encoding="utf-8", errors="replace", capture_output=True, **kw)
    if r.returncode:
        sys.exit(f"Failed: {' '.join(map(str, cmd))}\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout


def say(text):
    print(text, flush=True)


def python(work, to):
    """A Python that runs from any folder, without the parts that a program without a terminal does not need."""
    run("uv", "python", "install", PYTHON, "--install-dir", work / "python", "--no-bin")
    src = next(p for p in (work / "python").glob(f"cpython-{PYTHON}-macos-*") if not p.is_symlink())
    shutil.copytree(src, to, symlinks=True)
    for f in (to / "lib" / "python3.13").glob("_sysconfigdata_*.py"):     # uv writes the folder into it
        f.write_text(f.read_text(encoding="utf-8").replace(str(src), "/install"), encoding="utf-8")
    return to / "bin" / "python3.13"


def strip(to, patterns):
    for pattern in patterns:
        for p in to.glob(pattern):
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()


def licences(site, libs, to):
    """Whoever gets the application gets the licence of everything in it. libs: the names of the libraries of the geometry kernel."""
    bare = {d.name.split("-")[0] for d in site.glob("*.dist-info") if not any(re.search("licen|copying", p.name, re.I) for p in d.rglob("*"))}
    if new := sorted((bare - BARE) | (libs - KERNEL)):
        sys.exit(f"No licence text for {', '.join(new)}. Add it to packaging/licences and to the lists in {Path(__file__).name}")
    shutil.copytree(HERE / "licences", to)


def sources(to):
    for name in SOURCES:
        src, dst = ROOT / name, to / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", ".*"))
        else:
            shutil.copyfile(src, dst)


def compiled(exe, top, *folders):
    """Compiles the sources, so that Python never writes into the application. Without a time stamp: a copy of the application has new dates, and Python would compile again."""
    for p in list(top.rglob("__pycache__")):
        shutil.rmtree(p)
    run(exe, "-B", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", top, *folders)
    stamped = [p for p in top.rglob("*.pyc") if p.read_bytes()[4:8] != b"\x01\0\0\0"]
    if stamped:
        sys.exit(f"Compiled with a time stamp: {', '.join(map(str, stamped[:5]))}")


def nameless(top):
    """Whoever builds it does not tell their name to everybody."""
    private = [p for p in top.rglob("*") if p.is_file() and not p.is_symlink() and str(Path.home()).encode() in p.read_bytes()]
    if private:
        sys.exit(f"Your home folder is named in {', '.join(map(str, private[:5]))}")


def version_of_mechdraw():
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "mechdraw" / "__init__.py").read_text(encoding="utf-8"))[1]


def binaries(top):
    for p in sorted(top.rglob("*")):
        if p.is_file() and not p.is_symlink():
            with open(p, "rb") as f:
                if f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                    yield p


def oldest_system(files):
    """The first macOS on which every part runs."""
    found = {tuple(map(int, v.split("."))) for v in re.findall(r"minos (\d+\.\d+)", run("otool", "-arch", os.uname().machine, "-l", *files))}
    return ".".join(map(str, max(found)))


def build(out, work):
    version = version_of_mechdraw()
    app = out / "Mechdraw.app"
    if app.exists():
        shutil.rmtree(app)
    inside, res = app / "Contents", app / "Contents" / "Resources"
    (inside / "MacOS").mkdir(parents=True)
    res.mkdir()

    say("Python")
    exe = python(work, res / "python")
    lib = res / "python" / "lib" / "libpython3.13.dylib"
    run("install_name_tool", "-id", "@rpath/libpython3.13.dylib", lib)
    say("The program")
    run("clang", "-O2", "-Wall", "-mmacosx-version-min=11.0", "-I", res / "python" / "include" / "python3.13", HERE / "launcher.c", "-L", lib.parent, "-lpython3.13",
        "-Wl,-rpath,@executable_path/../Resources/python/lib", "-o", inside / "MacOS" / "Mechdraw")
    say("Packages")
    run("uv", "pip", "install", "--python", exe, "--break-system-packages", "--require-hashes", "--no-deps", "--link-mode", "copy", "-r", HERE / "requirements.lock")
    strip(res / "python", SPARE)
    for p in (res / "python" / "bin").iterdir():         # commands of the packages, with the path of this computer in them
        if not p.name.startswith("python"):
            p.unlink()

    say("Mechdraw")
    sources(res / "app")
    site = res / "python" / "lib" / "python3.13" / "site-packages"
    licences(site, {re.match(r"lib(.+?)\.[\d.]*dylib", p.name)[1] for p in (site / "OCP" / ".dylibs").glob("lib*.dylib") if not p.name.startswith("libTK")}, res / "licences")
    (site / "mechdraw.pth").write_text("../../../../app\n", encoding="utf-8")
    (site / "sitecustomize.py").write_text(START, encoding="utf-8")
    compiled(exe, res, res / "python" / "lib" / "python3.13", res / "app" / "mechdraw")
    nameless(app)

    run(exe, "-B", HERE / "icon.py", res / "Mechdraw.icns")
    parts = list(binaries(app))
    system = oldest_system(parts)
    (inside / "Info.plist").write_bytes(plistlib.dumps(dict(
        CFBundleName="Mechdraw", CFBundleDisplayName="Mechdraw", CFBundleIdentifier="app.mechdraw", CFBundleExecutable="Mechdraw", CFBundleIconFile="Mechdraw",
        CFBundlePackageType="APPL", CFBundleShortVersionString=version, CFBundleVersion=version, CFBundleInfoDictionaryVersion="6.0", CFBundleDevelopmentRegion="en",
        LSMinimumSystemVersion=system, LSApplicationCategoryType="public.app-category.graphics-design", NSHighResolutionCapable=True,
        NSAppSleepDisabled=True,                         # a long drawing goes on when the window is covered
        NSAppTransportSecurity=dict(NSAllowsLocalNetworking=True))))
    say("Signature")
    run("codesign", "--force", "--sign", "-", *parts)
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    return app, version, system


def image(app, version, work):
    """The disk image: the application, a link to the folder where it belongs, and one to the licences."""
    to = app.parent / f"Mechdraw-{version}-{'apple-silicon' if os.uname().machine == 'arm64' else 'intel'}.dmg"
    top = work / "image"
    shutil.rmtree(top, ignore_errors=True)
    top.mkdir(parents=True)
    run("cp", "-Rc", app, top)                           # a clone: takes no room
    (top / "Applications").symlink_to("/Applications")
    (top / "Licences").symlink_to("Mechdraw.app/Contents/Resources/licences")
    to.unlink(missing_ok=True)
    run("hdiutil", "create", "-volname", "Mechdraw", "-srcfolder", top, "-fs", "HFS+", "-format", "ULMO", to)
    shutil.rmtree(top)
    return to


def main():
    ap = argparse.ArgumentParser(description="Build Mechdraw.app")
    ap.add_argument("-o", "--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--no-image", action="store_true", help="only the application, no disk image")
    a = ap.parse_args()
    if sys.platform != "darwin":
        sys.exit("The Mac application can only be built on a Mac")
    for tool, get in (("uv", "https://docs.astral.sh/uv"), ("clang", "xcode-select --install")):
        if not shutil.which(tool):
            sys.exit(f"{tool} is missing: {get}")
    out = a.out.resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    app, version, system = build(out, work)
    size = int(run("du", "-sk", app).split()[0]) / 1024
    say(f"{app}  {size:.0f} MB, macOS {system} or later")
    if not a.no_image:
        say("Disk image")
        dmg = image(app, version, work)
        say(f"{dmg}  {dmg.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
