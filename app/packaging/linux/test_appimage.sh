#!/bin/bash
# Runs a built AppImage on a clean Ubuntu (no Python packages) with a virtual desktop; screenshots to /out.
#   docker run --rm -v <folder with the AppImage>:/out ubuntu:24.04 bash /out/test_appimage.sh
set -u
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -qq -y --no-install-recommends xvfb openbox imagemagick xterm >/dev/null 2>&1
Xvfb :99 -screen 0 1600x900x24 >/dev/null 2>&1 &
export DISPLAY=:99
sleep 1
openbox >/dev/null 2>&1 &
xterm -geometry 90x24+300+350 >/dev/null 2>&1 &
sleep 1
APP=$(ls /out/*.AppImage | head -1)
echo "python3 on this system: $(command -v python3 || echo none)"
timeout 70 "$APP" --appimage-extract-and-run > /out/appimage_run.log 2>&1 &
APP_PID=$!
sleep 50
import -window root /out/appimage_desktop.png
wait $APP_PID
echo "data folder:"; ls ~/.local/share/ChibiAIDesktopCompanion/ 2>&1
tail -5 /out/appimage_run.log
