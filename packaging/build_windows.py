r"""Builds dist\Mechdraw, the application for Windows, and its installer. It runs on 64-bit Windows, for PCs with a processor of Intel or AMD.

    python packaging/build_windows.py        needs uv (https://docs.astral.sh/uv), the C++ compiler of Visual Studio and Inno Setup 6

Like the Mac application it holds a complete Python of its own, the packages of requirements.lock and the sources as they are:
Mechdraw\Mechdraw.exe     the program, see launcher_windows.c
         python           Python with all packages
         app              mechdraw, examples, docs and the skill
         licences         the licences of all of that, see packaging/licences
Nothing writes into it when it runs. GitHub builds it too, see .github/workflows/windows.yml, and docs/APP.md tells how it is published.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

from build_mac import HERE, PYTHON, ROOT, UNUSED, compiled, licences, nameless, run, say, sources, strip, version_of_mechdraw

SPARE = ("Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/turtle.py", "Lib/ensurepip", "DLLs/_tkinter*", "DLLs/tcl*", "DLLs/tk*", "DLLs/_test*", "DLLs/_ctypes_test*", "tcl", "include", "libs",
         "Scripts", "share", "Lib/site-packages/webview/lib/pywebview-android.jar", "Lib/site-packages/webview/lib/WebBrowserInterop*", *(f"Lib/site-packages/{p}" for p in UNUSED))
# The libraries of the geometry kernel have other names here than on a Mac. The last two are Microsoft's C++ runtime
NAMES = {"FreeImage": "freeimage", "jpeg8": "jpeg", "liblzma": "lzma", "libpng16": "png16", "libsharpyuv": "sharpyuv", "libwebp": "webp", "libwebpmux": "webpmux", "zlib": "z", "msvcp140": "c++", "vcomp140": "c++"}
LONGEST = 170                                            # characters of a path inside. Windows allows 259 with the folder of the application, which has the name of the person in it
START = '''"""Runs at every start of this Python: what it compiles belongs to the person and not into the application."""
import os
import sys

sys.dont_write_bytecode = True
os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Mechdraw", "cache", "numba"))
'''
RESOURCES = '''#include <windows.h>
1 ICON "{icon}"
1 RT_MANIFEST "launcher.manifest"
1 VERSIONINFO
FILEVERSION {numbers}
PRODUCTVERSION {numbers}
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "FileDescription", "Mechdraw"
      VALUE "ProductName", "Mechdraw"
      VALUE "OriginalFilename", "Mechdraw.exe"
      VALUE "FileVersion", "{version}"
      VALUE "ProductVersion", "{version}"
      VALUE "LegalCopyright", "MIT licence"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
'''
# No word about the scale of the screen: the window toolkit sets that itself
MANIFEST = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application><supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/></application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings><longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware></windowsSettings></application>
  <dependency><dependentAssembly><assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/></dependentAssembly></dependency>
</assembly>
'''


def tool(name, *folders, path=None):
    """Where a program is: in PATH or in its usual folder."""
    return shutil.which(name, path=path) or next((str(f) for d in folders if (f := Path(d) / f"{name}.exe").is_file()), None)


def compiler():
    """What Microsoft's compiler needs around it. A script of Visual Studio sets that up."""
    programs = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    finder = Path(programs) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    where = run(finder, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath").strip() if finder.is_file() else ""
    if not where:
        sys.exit("The C++ compiler of Visual Studio is missing: https://visualstudio.microsoft.com/downloads, Build Tools, Desktop development with C++")
    lines = run("cmd", "/c", "call", Path(where) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat", ">nul", "&&", "set").splitlines()
    return {k.upper(): v for k, v in (line.split("=", 1) for line in lines if "=" in line[1:])}


def program(python, work, version, to):
    (work / "launcher.manifest").write_text(MANIFEST, encoding="utf-8")
    numbers = ",".join((re.findall(r"\d+", version) + ["0"] * 4)[:4])
    (work / "launcher.rc").write_text(RESOURCES.format(icon=(HERE / "icon.ico").as_posix(), numbers=numbers, version=version), encoding="utf-8")
    env = compiler()
    rc, cl = (tool(n, path=env["PATH"]) for n in ("rc", "cl"))
    run(rc, "/nologo", "/fo", "launcher.res", "launcher.rc", cwd=work, env=env)
    run(cl, "/nologo", "/O2", "/W3", "/MT", "/utf-8", "/I", python / "include", HERE / "launcher_windows.c", "launcher.res", f"/Fe{to}", "/link", "/SUBSYSTEM:WINDOWS", "/MANIFEST:NO",
        f"/LIBPATH:{python / 'libs'}", "/DELAYLOAD:python313.dll", "delayimp.lib", "user32.lib", cwd=work, env=env)


def build(out, work):
    version = version_of_mechdraw()
    app = out / "Mechdraw"
    if app.exists():
        shutil.rmtree(app)
    app.mkdir(parents=True)

    say("Python")
    run("uv", "python", "install", f"cpython-{PYTHON}-windows-x86_64-none", "--install-dir", work / "python", "--no-bin", "--no-registry")
    python = app / "python"
    shutil.copytree(next(p for p in (work / "python").glob(f"cpython-{PYTHON}-windows-x86_64-*") if not p.is_symlink()), python)
    exe, site = python / "python.exe", python / "Lib" / "site-packages"
    say("The program")
    program(python, work, version, app / "Mechdraw.exe")
    say("Packages")
    run("uv", "pip", "install", "--python", exe, "--break-system-packages", "--require-hashes", "--no-deps", "--link-mode", "copy", "-r", HERE / "requirements.lock")
    strip(python, SPARE)

    say("Mechdraw")
    sources(app / "app")
    (app / "app" / "packaging").mkdir()
    shutil.copyfile(HERE / "icon.ico", app / "app" / "packaging" / "icon.ico")       # for the window
    libs = {re.sub(r"-[0-9a-f]{32}$", "", p.stem) for p in (site / "cadquery_ocp_novtk.libs").glob("*.dll")}
    licences(site, {NAMES.get(n, n) for n in libs if not n.startswith("TK")}, app / "licences")
    (site / "mechdraw.pth").write_text("..\\..\\..\\app\n", encoding="utf-8")
    (site / "sitecustomize.py").write_text(START, encoding="utf-8")
    compiled(exe, app, python / "Lib", app / "app" / "mechdraw")
    if not os.environ.get("CI"):                         # the computers of GitHub have the same name for everybody, and some packages are built there
        nameless(app)
    for p in list(app.rglob("*.pyc")):
        if len(str(p.relative_to(app))) > LONGEST:       # Python reads the source in its place
            p.unlink()
    longest = max((str(p.relative_to(app)) for p in app.rglob("*")), key=len)
    if len(longest) > LONGEST:
        sys.exit(f"This path is too long for Windows, once the application is in the folder of a person: {longest}")
    return app, version


def main():
    ap = argparse.ArgumentParser(description="Build the application for Windows")
    ap.add_argument("-o", "--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--no-installer", action="store_true", help="only the folder with the application")
    a = ap.parse_args()
    if sys.platform != "win32":
        sys.exit("The application for Windows can only be built on Windows. GitHub does it too, see docs/APP.md")
    inno = tool("ISCC", r"C:\Program Files (x86)\Inno Setup 6", r"C:\Program Files\Inno Setup 6", Path.home() / r"AppData\Local\Programs\Inno Setup 6")
    if not tool("uv"):
        sys.exit("uv is missing: https://docs.astral.sh/uv")
    if not inno and not a.no_installer:
        sys.exit("Inno Setup 6 is missing: https://jrsoftware.org/isinfo.php")
    out = a.out.resolve()
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    app, version = build(out, work)
    say(f"{app}  {sum(p.stat().st_size for p in app.rglob('*') if p.is_file()) / 1e6:.0f} MB")
    if not a.no_installer:
        say("Installer")
        run(inno, "/Q", f"/DVersion={version}", f"/DApplication={app}", f"/O{out}", HERE / "windows.iss")
        setup = out / f"Mechdraw-{version}-windows.exe"
        say(f"{setup}  {setup.stat().st_size / 1e6:.0f} MB, SHA-256 {hashlib.sha256(setup.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
