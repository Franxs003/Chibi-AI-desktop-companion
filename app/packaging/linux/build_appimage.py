"""Builds the Linux release: one .AppImage file that runs on most desktop Linux systems (x86-64).

Run on Linux (or in the build container, see README-linux.md):
    python3 packaging/linux/build_appimage.py [output folder]

Needs: python3 with the app's requirements + pyinstaller, python3-tk, and appimagetool (downloaded
automatically from the AppImage project's GitHub releases if it isn't installed).
Output: <output>/<APP_ID>-<VERSION>-x86_64.AppImage
"""
import os
import shutil
import stat
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, SRC)
sys.path.insert(0, os.path.dirname(HERE))
from branding import APP_ID, APP_NAME, DEFAULT_PACKS, REPO, VERSION  # noqa: E402
import build  # noqa: E402  (the Windows build script: icon, PyInstaller settings)

TOOL_URL = "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
LINUX_MODULES = ("linuxport", "linuxport.win32", "linuxport.x11", "linuxport.layered", "linuxport.volume",
                 "linuxport.winreg_vdf", "Xlib", "steamctl", "PIL.ImageTk", "PIL._tkinter_finder")


def appimagetool(work):
    found = shutil.which("appimagetool")
    if found:
        return found
    path = os.path.join(work, "appimagetool")
    if not os.path.exists(path):
        print("Downloading appimagetool from", TOOL_URL)
        urllib.request.urlretrieve(TOOL_URL, path)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def main():
    out = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else build.OUT
    os.makedirs(build.WORK, exist_ok=True)
    build.neutral_icon()
    png = os.path.join(build.WORK, "app.png")
    from PIL import Image
    Image.open(build.ICON).convert("RGBA").resize((256, 256)).save(png)

    # PyInstaller with the same settings as Windows, plus the Linux layer; a name without spaces
    build.APP_NAME = APP_ID
    real_run = subprocess.run

    def run(args, **kw):
        if args[:3] == [sys.executable, "-m", "PyInstaller"]:
            extra = ["--add-data", f"{png}{os.pathsep}."]
            for m in LINUX_MODULES:
                extra += ["--hidden-import", m]
            extra += ["--collect-all", "Xlib"]
            args = args[:-1] + extra + args[-1:]
        return real_run(args, **kw)
    build.subprocess.run = run
    app_dir = build.pyinstaller(DEFAULT_PACKS)
    build.subprocess.run = real_run

    # AppDir: the app + launcher + menu entry + icon
    appdir = os.path.join(build.WORK, "AppDir")
    shutil.rmtree(appdir, ignore_errors=True)
    shutil.copytree(app_dir, os.path.join(appdir, "usr", "lib", APP_ID))
    shutil.copy(png, os.path.join(appdir, f"{REPO}.png"))
    shutil.copy(png, os.path.join(appdir, ".DirIcon"))
    with open(os.path.join(appdir, f"{REPO}.desktop"), "w", encoding="utf-8") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={APP_NAME}\n"
                "Comment=A chibi AI companion for your desktop\n"
                f"Exec={APP_ID}\nIcon={REPO}\nTerminal=false\nCategories=Utility;\n")
    run_sh = os.path.join(appdir, "AppRun")
    with open(run_sh, "w", encoding="utf-8") as f:
        f.write('#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\n'
                f'exec "$HERE/usr/lib/{APP_ID}/{APP_ID}" "$@"\n')
    os.chmod(run_sh, 0o755)

    os.makedirs(out, exist_ok=True)
    target = os.path.join(out, f"{APP_ID}-{VERSION}-x86_64.AppImage")
    env = dict(os.environ, ARCH="x86_64", APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([appimagetool(build.WORK), "--no-appstream", appdir, target], check=True, env=env)
    print("Built", target)


if __name__ == "__main__":
    main()
