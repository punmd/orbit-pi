"""Lightweight Docker Engine Unix-socket client using httpx (zero extra pip deps)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.security import redact_secrets

DOCKER_SOCK = Path("/var/run/docker.sock")
SAFE_CONTAINER_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")

KNOWN_CONTAINER_ALIASES = {
    "gold": "orbit-gold-bot",
    "trading": "orbit-gold-bot",
    "ทอง": "orbit-gold-bot",
    "pos": "orbit-family-pos",
    "หน้าร้าน": "orbit-family-pos",
    "briefing": "orbit-briefing-web",
    "ข่าว": "orbit-briefing-web",
    "media": "orbit-media-downloader",
    "downloader": "orbit-media-downloader",
    "adblock": "orbit-adblock",
    "dns": "orbit-adblock",
    "n8n": "orbit-n8n",
    "portainer": "orbit-portainer",
    "filebrowser": "orbit-filebrowser",
    "kuma": "orbit-uptime-kuma",
    "uptime": "orbit-uptime-kuma",
    "samba": "orbit-samba",
    "okam": "orbit-okam-bridge",
    "multi-agents": "orbit-multi-agents",
}


def find_container_in_text(message: str) -> Optional[str]:
    """Identify a specific OrbitPi container mentioned by name or alias in user text."""
    low = message.lower()
    explicit = re.search(r"\b(orbit-[a-z0-9-]+)\b", low)
    if explicit:
        return explicit.group(1)
    for alias, cname in KNOWN_CONTAINER_ALIASES.items():
        if alias in low:
            return cname
    return None


def _docker_client(timeout: float = 6.0) -> httpx.AsyncClient:
    transport = httpx.AsyncHTTPTransport(uds=str(DOCKER_SOCK))
    return httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=timeout)


def _strip_docker_log_headers(raw: bytes) -> str:
    """Decode Docker multiplexed log stream (8-byte header per frame) cleanly."""
    out: List[bytes] = []
    i = 0
    n = len(raw)
    # Check if payload looks like multiplexed frames (stream type 1 or 2, bytes 1..3 are 0)
    if n >= 8 and raw[0] in (1, 2) and raw[1:4] == b"\x00\x00\x00":
        while i + 8 <= n:
            stream_type = raw[i]
            size = int.from_bytes(raw[i + 4 : i + 8], "big")
            if stream_type not in (0, 1, 2) or i + 8 + size > n:
                return raw.decode("utf-8", errors="replace")
            out.append(raw[i + 8 : i + 8 + size])
            i += 8 + size
        return b"".join(out).decode("utf-8", errors="replace")
    return raw.decode("utf-8", errors="replace")


async def list_containers() -> Dict[str, Any]:
    """List all Docker containers with state, status, image, and health."""
    if not DOCKER_SOCK.exists():
        return {"available": False, "containers": [], "running": 0, "total": 0}
    try:
        async with _docker_client(timeout=5.0) as client:
            r = await client.get("/containers/json?all=1")
            r.raise_for_status()
            rows = r.json()
        containers: List[Dict[str, Any]] = []
        for c in rows:
            names = c.get("Names") or []
            name = names[0].lstrip("/") if names else (c.get("Id", "")[:12])
            state = (c.get("State") or "").lower()
            status_txt = c.get("Status") or state
            health = "none"
            if "(healthy)" in status_txt:
                health = "healthy"
            elif "(unhealthy)" in status_txt:
                health = "unhealthy"
            elif "(health: starting)" in status_txt:
                health = "starting"
            containers.append(
                {
                    "id": (c.get("Id") or "")[:12],
                    "name": name,
                    "state": state,
                    "status": status_txt,
                    "health": health,
                    "image": c.get("Image") or "",
                }
            )
        containers.sort(key=lambda x: (x["state"] != "running", x["name"]))
        running = sum(1 for c in containers if c["state"] == "running")
        return {
            "available": True,
            "containers": containers,
            "running": running,
            "total": len(containers),
        }
    except Exception as exc:
        return {"available": False, "error": str(exc), "containers": [], "running": 0, "total": 0}


async def restart_container(name: str) -> Dict[str, Any]:
    """Safely restart a container by name (blocks self-restart to avoid dropping the API mid-call)."""
    if not DOCKER_SOCK.exists():
        return {"ok": False, "error": "Docker socket not mounted"}
    if not SAFE_CONTAINER_RE.match(name):
        return {"ok": False, "error": "Invalid container name"}
    if name == "orbit-multi-agents":
        return {"ok": False, "error": "ไม่สามารถสั่งรีสตาร์ท Control Center ตัวเองผ่านหน้านี้ได้ (ใช้ Portainer แทน)"}
    try:
        async with _docker_client(timeout=20.0) as client:
            r = await client.post(f"/containers/{name}/restart?t=5")
            if r.status_code in (200, 204):
                return {"ok": True, "name": name}
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def get_container_logs(name: str, tail: int = 80) -> Dict[str, Any]:
    """Fetch last N lines of stdout/stderr logs for a container."""
    if not DOCKER_SOCK.exists():
        return {"ok": False, "error": "Docker socket not mounted", "logs": ""}
    if not SAFE_CONTAINER_RE.match(name):
        return {"ok": False, "error": "Invalid container name", "logs": ""}
    clamped_tail = max(10, min(int(tail), 300))
    try:
        async with _docker_client(timeout=8.0) as client:
            r = await client.get(
                f"/containers/{name}/logs",
                params={"stdout": "1", "stderr": "1", "tail": str(clamped_tail), "timestamps": "0"},
            )
            if r.status_code >= 400:
                return {"ok": False, "error": f"HTTP {r.status_code}", "logs": ""}
            text = redact_secrets(_strip_docker_log_headers(r.content))
            return {"ok": True, "name": name, "logs": text}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "logs": ""}
