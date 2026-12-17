"""Linux feature check, run inside the test box after Xvfb + Openbox are up (see test_in_docker.sh)."""
import os
import subprocess
import sys
import time

sys.path.insert(0, "/app")
import linuxport
linuxport.install()
import pc
import world
import actions
import volume
import steamctl

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name, detail)


subprocess.Popen(["xterm", "-geometry", "80x24+400+300"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2)
wins = pc.app_windows(set())
check("lists app windows", any("xterm" in t.lower() or "xterm" in e for h, t, e in wins), wins)
mons = world.monitors()
check("monitors", mons and mons[0][0] == (0, 0, 1600, 900), mons)
found = pc.find_window("xterm")
check("find window by name", found, found)
if found:
    h = found[0]
    rc = world.rect(h)
    check("window rect", rc and rc[2] - rc[0] >= 300, rc)
    check("perch candidates", h in world.perch_candidates(set(), mons[0][1]))
    print(pc.window_action("left", "xterm"))
    time.sleep(1)
    rc2 = world.rect(h)
    check("snap window left", rc2 and rc2[0] <= 5 and rc2[2] - rc2[0] <= 810, rc2)
    pc.focus(h, 1)
    check("focus window", world.foreground_exe()[1] == h, world.foreground_exe())
    exe = world.exe_of(h)
    check("exe name of a window", exe == "xterm", exe)
check("cursor", isinstance(world.cursor()[0], int), world.cursor())
check("cpu usage", 0 <= world.CPU().usage() <= 100)
rep = pc.health_report(10)
check("PC health report", "RAM" in rep and "GB free" in rep, rep.replace("\n", " | "))
check("battery (none here)", world.battery() is None)
check("volume without sound server", volume.get() is None and volume.switch_output() == "I can't find any sound devices!")
check("steam not installed", steamctl.steam_path() == "" and steamctl.installed() == {})
print(actions.run_command("echo hello from bash"))
check("run command in bash", actions.run_command("echo hi") == "Done! hi")
check("action help says bash", "bash" in actions.ACTION_HELP and "PowerShell" not in actions.ACTION_HELP)
print("ALL PASSED" if ok else "SOME FAILED")
