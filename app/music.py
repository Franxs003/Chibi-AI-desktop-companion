"""Knows what's playing (Spotify, browser, ...) by asking Windows' own media controls.

A small hidden PowerShell process reports changes; it closes by itself if the app does.
"""
import base64
import json
import os
import re
import subprocess
import threading

from storage import log

SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, $t) { $k = $as.MakeGenericMethod($t).Invoke($null, @($op)); [void]$k.Wait(3000); $k.Result }
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$m = Wait-Op ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$last = $null
while (Get-Process -Id PARENT_PID) {
  $o = @{ title = ''; artist = ''; playing = $false; app = '' }
  $s = $m.GetCurrentSession()
  if ($s) {
    $p = Wait-Op ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    $o.title = "$($p.Title)"; $o.artist = "$($p.Artist)"; $o.app = "$($s.SourceAppUserModelId)"
    $o.playing = "$($s.GetPlaybackInfo().PlaybackStatus)" -eq 'Playing'
  }
  $j = $o | ConvertTo-Json -Compress
  if ($j -ne $last) { $last = $j; [Console]::Out.WriteLine($j); [Console]::Out.Flush() }
  Start-Sleep -Seconds 3
}
"""


class Music:
    def __init__(self, on_change=None):
        self.now = {"title": "", "artist": "", "playing": False, "app": ""}
        self.on_change = on_change
        self.proc = None

    def start(self):
        if os.name != "nt":                      # Linux: playerctl follows the active media player (MPRIS)
            fmt = '{"title":"{{markup_escape(title)}}","artist":"{{markup_escape(artist)}}",' \
                  '"playing":{{lc(status)}},"app":"{{playerName}}"}'
            try:
                self.proc = subprocess.Popen(["playerctl", "--follow", "metadata", "--format", fmt],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                             stdin=subprocess.DEVNULL)
            except OSError as e:
                log.warning("Music awareness needs playerctl: %s", e)
                return
            threading.Thread(target=self._read, daemon=True, name="music").start()
            return
        code = base64.b64encode(SCRIPT.replace("PARENT_PID", str(os.getpid())).encode("utf-16-le")).decode()
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            log.warning("Music awareness unavailable: %s", e)
            return
        threading.Thread(target=self._read, daemon=True, name="music").start()

    def _read(self):
        for raw in self.proc.stdout:
            line = raw.decode("utf-8-sig").replace('"playing":playing', '"playing":true')
            line = re.sub(r'"playing":(?:paused|stopped\b|(?=[,}]))', '"playing":false', line)   # Linux words only
            try:
                new = json.loads(line)
            except ValueError:
                continue
            changed = new.get("playing") and new.get("title") and new["title"] != self.now.get("title")
            self.now = new
            if changed and self.on_change:
                self.on_change(self.describe())

    @property
    def playing(self):
        return bool(self.now.get("playing"))

    def describe(self):
        t, a = self.now.get("title", "").strip(), self.now.get("artist", "").strip()
        return (f"\"{t}\" by {a}" if a else f"\"{t}\"") if t else ""

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
