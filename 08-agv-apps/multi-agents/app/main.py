"""OrbitPi Multi-Agent Command Hub — FastAPI Server & Web Chat UI."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import HubConfig
from app.orchestrator import handle_user_message

API_KEY = os.getenv("AGENT_HUB_API_KEY", "").strip()
app = FastAPI(title="OrbitPi Multi-Agent Command Hub", version="1.0.0")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.get("/", response_class=HTMLResponse)
def web_ui():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    cfg = HubConfig()
    return {
        "status": "ok",
        "ai_enabled": bool(cfg.gemini_api_key),
        "model": cfg.gemini_model if cfg.gemini_api_key else "fallback",
        "agents": [
            "Coordinator Agent",
            "Ops & Remote Agent",
            "POS & Business Agent",
            "Market & Trading Agent",
            "Briefing & Trends Agent",
        ],
    }


@app.post("/api/chat")
async def chat(req: ChatRequest, x_api_key: Optional[str] = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    cfg = HubConfig()
    return await handle_user_message(req.message, cfg)
