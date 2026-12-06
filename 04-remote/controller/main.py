"""OrbitPi Remote Controller API — WoL, MQTT (Car Android / IoT), and PC Host Agent Proxy."""
import os
import socket
from pathlib import Path
from typing import Optional

import httpx
import paho.mqtt.publish as mqtt_publish
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

API_TOKEN = os.getenv("REMOTE_API_TOKEN", "changeme")
MQTT_HOST = os.getenv("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
DEFAULT_PC_MAC = os.getenv("DEFAULT_PC_MAC", "AA:BB:CC:DD:EE:FF")
DEFAULT_PC_BROADCAST = os.getenv("DEFAULT_PC_BROADCAST", "255.255.255.255")
DEFAULT_PC_AGENT_URL = os.getenv("DEFAULT_PC_AGENT_URL", "")

app = FastAPI(title="OrbitPi Remote Controller", version="1.0.0")


def verify_token(authorization: Optional[str]) -> None:
    if not authorization or authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid or missing Bearer token")


class WoLRequest(BaseModel):
    mac: str = DEFAULT_PC_MAC
    broadcast: str = DEFAULT_PC_BROADCAST
    port: int = 9


class MQTTCommand(BaseModel):
    topic: str = "orbitpi/car/cmd"
    payload: str


class AgentAction(BaseModel):
    agent_url: Optional[str] = None
    action: str  # metrics | lock | sleep | shutdown


def send_magic_packet(mac: str, broadcast: str, port: int = 9) -> None:
    cleaned = mac.replace(":", "").replace("-", "").strip()
    if len(cleaned) != 12:
        raise ValueError("Invalid MAC address format")
    mac_bytes = bytes.fromhex(cleaned)
    packet = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast, port))


@app.get("/", response_class=HTMLResponse)
def web_panel():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok", "mqtt_host": MQTT_HOST}


@app.post("/api/wol")
def trigger_wol(req: WoLRequest, authorization: Optional[str] = Header(default=None)):
    verify_token(authorization)
    try:
        send_magic_packet(req.mac, req.broadcast, req.port)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"sent": True, "mac": req.mac, "broadcast": req.broadcast}


@app.post("/api/mqtt/publish")
def publish_mqtt(cmd: MQTTCommand, authorization: Optional[str] = Header(default=None)):
    verify_token(authorization)
    try:
        mqtt_publish.single(cmd.topic, payload=cmd.payload, hostname=MQTT_HOST, port=MQTT_PORT)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"MQTT error: {exc}") from exc
    return {"published": True, "topic": cmd.topic, "payload": cmd.payload}


@app.post("/api/agent")
async def proxy_host_agent(req: AgentAction, authorization: Optional[str] = Header(default=None)):
    verify_token(authorization)
    target = (req.agent_url or DEFAULT_PC_AGENT_URL).rstrip("/")
    if not target:
        raise HTTPException(status_code=400, detail="agent_url is required")
    endpoint = "/metrics" if req.action == "metrics" else f"/power/{req.action}"
    method = "GET" if req.action == "metrics" else "POST"
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.request(
            method,
            f"{target}{endpoint}",
            headers={"Authorization": f"Bearer {API_TOKEN}"},
        )
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)
    return resp.json()
