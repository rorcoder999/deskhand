"""Thin wrappers around Windows. The only module that changes the laptop's state."""

from __future__ import annotations

import ctypes
import datetime as dt
import logging
import os
import subprocess
from typing import Protocol

import psutil

from .apps import process_belongs

logger = logging.getLogger(__name__)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0)

_MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1}
_KEYEVENTF_KEYUP = 0x0002


class System(Protocol):
    def screenshot(self) -> bytes: ...
    def status(self) -> str: ...
    def is_locked(self) -> bool: ...
    def lock(self) -> None: ...
    def set_volume(self, level: int) -> None: ...
    def mute(self) -> None: ...
    def media(self, key: str) -> None: ...
    def sleep(self) -> None: ...
    def restart(self, delay_s: int) -> bool: ...
    def shutdown(self, delay_s: int) -> bool: ...
    def cancel_shutdown(self) -> bool: ...
    def close_app(self, app_id: str, app_name: str, exe_names: list[str]) -> tuple[int, int]: ...
    def run(self, argv: list[str]) -> None: ...


def _endpoint_volume():
    """The default speaker's volume control (works across pycaw versions)."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    endpoint = getattr(speakers, "EndpointVolume", None)
    if endpoint is not None:
        return endpoint
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def _gb(n: float) -> str:
    return f"{n / 1024**3:.1f} GB"


class WindowsSystem:
    def screenshot(self) -> bytes:
        import mss
        import mss.tools

        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])  # every monitor in one image
            return mss.tools.to_png(shot.rgb, shot.size)

    def status(self) -> str:
        lines = []
        battery = psutil.sensors_battery()
        if battery is not None:
            plugged = "plugged in" if battery.power_plugged else "on battery"
            lines.append(f"🔋 {battery.percent:.0f}% ({plugged})")
        lines.append(f"🧠 CPU {psutil.cpu_percent(interval=0.5):.0f}%")
        mem = psutil.virtual_memory()
        lines.append(f"💾 RAM {_gb(mem.used)} / {_gb(mem.total)} ({mem.percent:.0f}%)")
        disk = psutil.disk_usage("C:\\")
        lines.append(f"🗄️ C: {_gb(disk.free)} free of {_gb(disk.total)}")
        gpu = self._gpu_line()
        if gpu:
            lines.append(gpu)
        uptime = dt.datetime.now() - dt.datetime.fromtimestamp(psutil.boot_time())
        hours, rem = divmod(int(uptime.total_seconds()), 3600)
        lines.append(f"⏱️ Up {hours}h {rem // 60}m")
        if self.is_locked():
            lines.append("🔒 Locked")
        return "\n".join(lines)

    def _gpu_line(self) -> str | None:
        try:
            out = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=NO_WINDOW,
            ).stdout.strip()
            name, util, used, total = (p.strip() for p in out.splitlines()[0].split(","))
            return f"🎮 {name}: {util}% · {used}/{total} MB"
        except Exception:  # GPU line is optional
            return None

    def is_locked(self) -> bool:
        return any(
            (p.info.get("name") or "").lower() == "logonui.exe"
            for p in psutil.process_iter(["name"])
        )

    def lock(self) -> None:
        ctypes.windll.user32.LockWorkStation()

    def set_volume(self, level: int) -> None:
        endpoint = _endpoint_volume()
        endpoint.SetMute(0, None)
        endpoint.SetMasterVolumeLevelScalar(level / 100, None)

    def mute(self) -> None:
        _endpoint_volume().SetMute(1, None)

    def media(self, key: str) -> None:
        vk = _MEDIA_KEYS[key]
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)

    def sleep(self) -> None:
        self.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])

    def restart(self, delay_s: int) -> bool:
        return self._ok(["shutdown", "/r", "/t", str(delay_s)])

    def shutdown(self, delay_s: int) -> bool:
        return self._ok(["shutdown", "/s", "/t", str(delay_s)])

    def cancel_shutdown(self) -> bool:
        # Exit code 1116 means nothing was scheduled.
        return self._ok(["shutdown", "/a"])

    @staticmethod
    def _ok(argv: list[str]) -> bool:
        """Run and wait; True when Windows accepted it (exit code 0)."""
        return subprocess.run(argv, capture_output=True, timeout=15, creationflags=NO_WINDOW).returncode == 0

    def close_app(self, app_id: str, app_name: str, exe_names: list[str]) -> tuple[int, int]:
        """Ask the app to close (like clicking X), never force-kill.

        Returns (processes that exited, processes still running).
        """
        procs = [
            p
            for p in psutil.process_iter(["name", "exe"])
            if p.pid != os.getpid()
            and process_belongs(app_id, app_name, exe_names, p.info.get("name") or "", p.info.get("exe") or "")
        ]
        if not procs:
            return 0, 0
        # taskkill without /F sends WM_CLOSE, so apps can show their save prompt.
        argv = ["taskkill"]
        for p in procs:
            argv += ["/PID", str(p.pid)]
        subprocess.run(argv, capture_output=True, timeout=15, creationflags=NO_WINDOW)
        gone, alive = psutil.wait_procs(procs, timeout=8)
        return len(gone), len(alive)

    def run(self, argv: list[str]) -> None:
        subprocess.Popen(argv, creationflags=NO_WINDOW | DETACHED, close_fds=True)
