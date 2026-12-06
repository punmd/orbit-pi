"""OrbitPi PC Host Agent — Lightweight telemetry & power control over Tailscale."""
import os
import platform
import subprocess
import time
from typing import Optional

import psutil
from fastapi import FastAPI, Header, HTTPException

AGENT_TOKEN = os.getenv("REMOTE_API_TOKEN", "changeme")
app = FastAPI(title="OrbitPi PC Host Agent", version="1.0.0")


def verify(authorization: Optional[str]) -> None:
    if not authorization or authorization != f"Bearer {AGENT_TOKEN}":
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/metrics")
def get_metrics(authorization: Optional[str] = Header(default=None)):
    verify(authorization)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    battery = psutil.sensors_battery()
    return {
        "hostname": platform.node(),
        "os": platform.system(),
        "cpu_percent": psutil.cpu_percent(interval=0.5),
        "ram_percent": mem.percent,
        "ram_used_gb": round(mem.used / (1024**3), 2),
        "ram_total_gb": round(mem.total / (1024**3), 2),
        "disk_percent": disk.percent,
        "battery_percent": battery.percent if battery else None,
        "uptime_sec": int(time.time() - psutil.boot_time()),
    }


@app.post("/power/{action}")
def power_action(action: str, authorization: Optional[str] = Header(default=None)):
    verify(authorization)
    os_name = platform.system().lower()
    if action == "lock":
        if "windows" in os_name:
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
        else:
            subprocess.Popen(["loginctl", "lock-session"])
        return {"ok": True, "action": "lock"}
    if action == "sleep":
        if "windows" in os_name:
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        else:
            subprocess.Popen(["systemctl", "suspend"])
        return {"ok": True, "action": "sleep"}
    if action == "shutdown":
        if "windows" in os_name:
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
        else:
            subprocess.Popen(["shutdown", "-h", "now"])
        return {"ok": True, "action": "shutdown"}
    raise HTTPException(status_code=400, detail=f"Unsupported action: {action}")
