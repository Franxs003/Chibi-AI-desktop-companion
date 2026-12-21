"""Builds the release: a standalone app folder (no Python needed) and, if Inno Setup is installed, an installer.

    python packaging\\build.py                       # no characters included (the simple drawn one + the maker)
    python packaging\\build.py --with luna           # ship characters/luna as the starting character

Output: ..\\release\\<APP_NAME>\\  and  ..\\release\\<APP_NAME>-Setup-<VERSION>.exe
"""
import os
import shutil
import subprocess
import sys

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SRC)
from branding import APP_ID, APP_NAME, PUBLISHER, VERSION  # noqa: E402

OUT = os.path.join(os.path.dirname(SRC), "release")
WORK = os.path.join(OUT, "_build")
ICON = os.path.join(WORK, "release_icon.ico")
VOSK = os.path.join("models", "vosk-model-small-en-us-0.15")


def neutral_icon():
    """A simple speech-bubble icon (the app ships without anyone's character art)."""
    from PIL import Image, ImageDraw
    os.makedirs(WORK, exist_ok=True)
    s = 256
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((20, 30, 236, 190), radius=60, fill=(193, 95, 60, 255))
    d.polygon([(70, 180), (60, 236), (120, 186)], fill=(193, 95, 60, 255))
    for x in (78, 128, 178):
        d.ellipse((x - 16, 94, x + 16, 126), fill=(255, 250, 245, 255))
    d.polygon([(206, 18), (214, 42), (238, 50), (214, 58), (206, 82), (198, 58), (174, 50), (198, 42)],
              fill=(255, 210, 90, 255))
    im.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def pyinstaller(characters):
    data = [("default_config.json", "."), ("branding.py", "."), ("lang", "lang"), ("phone_web", "phone_web")]
    if os.path.isdir(os.path.join(SRC, VOSK)):                  # offline wake-word model (not in the repository)
        data.append((VOSK, VOSK))
    else:
        print(f"{VOSK} not found - the build will have no wake word until the model is added")
    for c in characters:
        here = os.path.join("characters", c)
        if not os.path.isdir(os.path.join(SRC, here)):          # source repository layout
            here = os.path.join("..", "character-packs", c)
        if not os.path.isdir(os.path.join(SRC, here)):
            print(f"Character pack '{c}' not found - skipped")
            continue
        data.append((here, os.path.join("characters", c)))
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
            "--name", APP_NAME, "--icon", ICON, "--distpath", OUT, "--workpath", os.path.join(WORK, "pyi"),
            "--specpath", WORK, "--contents-directory", "app"]
    for src, dst in data:
        args += ["--add-data", f"{os.path.join(SRC, src)}{os.pathsep}{dst}"]
    args += ["--add-data", f"{ICON}{os.pathsep}.", ]
    for pkg in ("vosk", "faster_whisper", "ctranslate2", "_sounddevice_data", "edge_tts", "pystray", "pynput"):
        args += ["--collect-all", pkg]
    for mod in ("companion", "study", "toys", "phone", "pc", "watcher", "charmaker", "character", "firstrun",
                "settings", "history", "play", "reminders", "watchlist", "volume", "coder", "codeview", "music",
                "speech", "voice", "av", "draw", "layered", "world", "mood", "memory", "brain", "actions",
                "llm", "websearch", "usage", "modelpicker", "i18n", "offline", "mistakes", "hwscan", "screenread", "library", "wikifetch",
                "steamctl"):
        args += ["--hidden-import", mod]
    args += ["--exclude-module", "libzim"]           # GPL-3.0: not shipped until the licence question is settled
    args += ["--paths", SRC, os.path.join(SRC, "nova.py")]
    subprocess.run(args, check=True, cwd=SRC)
    app_dir = os.path.join(OUT, APP_NAME)
    shutil.copy(ICON, os.path.join(app_dir, "app", "app.ico"))
    return app_dir


ISS = r'''
#define AppName "{name}"
[Setup]
AppId={{{{{guid}}}
AppName={{#AppName}}
AppVersion={version}
AppPublisher={publisher}
DefaultDirName={{localappdata}}\Programs\{{#AppName}}
DefaultGroupName={{#AppName}}
PrivilegesRequired=lowest
OutputDir={out}
OutputBaseFilename={{#AppName}}-Setup-{version}
SetupIconFile={icon}
UninstallDisplayIcon={{app}}\{{#AppName}}.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{appdir}\*"; DestDir: "{{app}}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{{userprograms}}\{{#AppName}}"; Filename: "{{app}}\{{#AppName}}.exe"
Name: "{{userdesktop}}\{{#AppName}}"; Filename: "{{app}}\{{#AppName}}.exe"; Tasks: desktopicon

[Run]
Filename: "{{app}}\{{#AppName}}.exe"; Description: "Start {{#AppName}} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{{userstartup}}\{{#AppName}}.lnk"
'''


def find_iscc():
    for p in (os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Inno Setup 6", "ISCC.exe"),
              os.path.join(os.environ.get("ProgramFiles", ""), "Inno Setup 6", "ISCC.exe"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe")):
        if os.path.exists(p):
            return p
    return shutil.which("iscc")


def installer(app_dir):
    iscc = find_iscc()
    if not iscc:
        print("Inno Setup isn't installed, so only the app folder was made. Install it with:\n"
              "    winget install JRSoftware.InnoSetup")
        return None
    import uuid
    guid = str(uuid.uuid5(uuid.NAMESPACE_DNS, APP_ID + ".desktop-companion")).upper()
    iss = os.path.join(WORK, "setup.iss")
    with open(iss, "w", encoding="utf-8-sig") as f:
        f.write(ISS.format(name=APP_NAME, guid=guid, version=VERSION, publisher=PUBLISHER or APP_NAME,
                           out=OUT, icon=ICON, appdir=app_dir))
    subprocess.run([iscc, "/Q", iss], check=True)
    return os.path.join(OUT, f"{APP_NAME}-Setup-{VERSION}.exe")


if __name__ == "__main__":
    from branding import DEFAULT_PACKS
    chars = sys.argv[sys.argv.index("--with") + 1:] if "--with" in sys.argv else list(DEFAULT_PACKS)
    neutral_icon()
    app = pyinstaller(chars)
    print("App folder:", app)
    exe = installer(app)
    if exe:
        print("Installer:", exe)
