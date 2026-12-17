#!/bin/bash
# Runs the app on a virtual X11 desktop and saves screenshots to /out.
#   docker run --rm -v <nova>:/app:ro -v <out>:/out chibi-linux-test bash /app/packaging/linux/test_in_docker.sh
set -u
mkdir -p /data /out
Xvfb :99 -screen 0 1600x900x24 >/dev/null 2>&1 &
sleep 1
openbox >/dev/null 2>&1 &
xterm -geometry 90x24+300+350 -T "Some window" >/dev/null 2>&1 &
sleep 1
export COMPANION_DATA=/data
python3 - <<'EOF'
import json
c = json.load(open("/app/default_config.json", encoding="utf-8-sig"))
c.update(name="Tester", character="fubuki", vosk_model="", voice_enabled=False, ui_language="en")
json.dump(c, open("/data/config.json", "w"))
EOF
cd /app
echo "== selftest"
python3 nova.py --selftest 2>&1 | tail -5
echo "== run"
timeout 25 python3 nova.py > /out/run.log 2>&1 &
APP_PID=$!
sleep 10
import -window root /out/desktop1.png
sleep 10
import -window root /out/desktop2.png
wmctrl -l > /out/windows.txt 2>&1
wait $APP_PID
echo "== log tail"
tail -25 /out/run.log
tail -25 /data/companion.log 2>/dev/null
