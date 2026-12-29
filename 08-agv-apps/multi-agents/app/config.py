"""Shared configuration and base types for OrbitPi Specialist Agents."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_BRIEFING = Path(__file__).resolve().parents[2] / "morning-briefing" / "dist" / "data.json"
DEFAULT_MEMORY_DB = Path("/ai-memory/ai-memory.sqlite") if Path("/ai-memory").exists() else (
    Path(__file__).resolve().parents[1] / "data" / "ai-memory.sqlite"
)


@dataclass
class HubConfig:
    nvidia_api_key: str = field(default_factory=lambda: os.getenv("NVIDIA_API_KEY", "").strip())
    nvidia_base_url: str = field(
        default_factory=lambda: os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
    )
    nvidia_model: str = field(
        default_factory=lambda: os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b").strip()
    )
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip())
    gemini_fallback_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    )
    openrouter_api_key: str = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", "").strip())
    openrouter_model: str = field(
        default_factory=lambda: os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free").strip()
    )
    # Optional Tailscale PC / Mac Local GPU LLM Offload (Ollama / OpenJarvis / vLLM OpenAI-compatible)
    local_llm_base_url: str = field(
        default_factory=lambda: os.getenv("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
    )
    local_llm_model: str = field(
        default_factory=lambda: os.getenv("LOCAL_LLM_MODEL", "qwen2.5:7b").strip()
    )
    local_llm_api_key: str = field(
        default_factory=lambda: os.getenv("LOCAL_LLM_API_KEY", "ollama").strip()
    )
    ai_memory_db: Path = field(
        default_factory=lambda: Path(os.getenv("AI_MEMORY_DB", str(DEFAULT_MEMORY_DB)))
    )
    n8n_tool_webhook_url: str = field(
        default_factory=lambda: os.getenv("N8N_TOOL_WEBHOOK_URL", "").strip()
    )
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip())
    telegram_system_topic_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_SYSTEM_TOPIC_ID", "4").strip())
    adblock_url: str = field(default_factory=lambda: os.getenv("ADBLOCK_API_URL", "http://127.0.0.1:8053").rstrip("/"))
    adblock_admin_key: str = field(default_factory=lambda: os.getenv("ADBLOCK_ADMIN_KEY", "").strip())
    pos_url: str = field(default_factory=lambda: os.getenv("POS_API_URL", "http://127.0.0.1:8060").rstrip("/"))
    pos_backup_key: str = field(default_factory=lambda: os.getenv("POS_BACKUP_KEY", "").strip())
    supabase_url: str = field(default_factory=lambda: os.getenv("SUPABASE_URL", "").rstrip("/"))
    supabase_anon_key: str = field(default_factory=lambda: os.getenv("SUPABASE_ANON_KEY", "").strip())
    pos_backup_dir: Path = field(default_factory=lambda: Path(os.getenv("POS_BACKUP_DIR", "/pos-backups")))
    trading_url: str = field(default_factory=lambda: os.getenv("TRADING_API_URL", "http://127.0.0.1:8070").rstrip("/"))
    media_url: str = field(default_factory=lambda: os.getenv("MEDIA_API_URL", "http://127.0.0.1:8088").rstrip("/"))
    briefing_url: str = field(default_factory=lambda: os.getenv("BRIEFING_API_URL", "http://127.0.0.1:8080").rstrip("/"))
    briefing_path: Path = field(
        default_factory=lambda: Path(os.getenv("BRIEFING_DATA_PATH", str(DEFAULT_BRIEFING)))
    )


@dataclass
class AgentResult:
    agent: str
    ok: bool
    summary: str
    data: Dict[str, Any] = field(default_factory=dict)
    tools_used: List[str] = field(default_factory=list)
    duration_ms: int = 0
    suggested_actions: List[Dict[str, str]] = field(default_factory=list)
