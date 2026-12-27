"""Security guardrails for OrbitPi AI Hub: Secret Redaction, Rate Limiting, and RAM Audit Log."""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List

BKK_TZ = timezone(timedelta(hours=7))

# Patterns that must never leak into logs, UI, or LLM prompts
_SECRET_PATTERNS = [
    # Bearer tokens (run BEFORE generic key:value so 'Authorization: Bearer <jwt>' is fully masked)
    re.compile(r"(?i)\b(Bearer)\s+([A-Za-z0-9._\-+/=]{10,})"),
    # JWTs standalone
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
    # Provider key prefixes (OpenAI/OpenRouter/NVIDIA/Google/Telegram bot token)
    re.compile(r"\b(nvapi-[A-Za-z0-9_\-]{12,}|sk-or-v1-[A-Za-z0-9_\-]{12,}|sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{20,})\b"),
    re.compile(r"\b\d{8,11}:[A-Za-z0-9_\-]{30,}\b"),
    # Key=Value env/cookie secrets
    re.compile(
        r"(?i)\b(api[_-]?key|token|secret|password|passwd|anon[_-]?key|service[_-]?role|authorization|c_user|xs)\s*([:=])\s*(['\"]?)([^\s'\",;}{]{6,})\3"
    ),
]


def redact_secrets(text: str) -> str:
    """Mask API keys, tokens, passwords, JWTs, and auth cookies before sending to UI or LLM."""
    if not text:
        return text
    out = _SECRET_PATTERNS[0].sub(r"\1 [REDACTED]", text)
    out = _SECRET_PATTERNS[1].sub("[REDACTED_JWT]", out)
    out = _SECRET_PATTERNS[2].sub("[REDACTED_KEY]", out)
    out = _SECRET_PATTERNS[3].sub("[REDACTED_TG_TOKEN]", out)
    out = _SECRET_PATTERNS[4].sub(r"\1\2[REDACTED]", out)
    return out


class SlidingWindowRateLimiter:
    """Lightweight RAM-only per-IP rate limiter (zero SD writes)."""

    def __init__(self, max_requests: int = 25, window_sec: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_sec = window_sec
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        cutoff = now - self.window_sec
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            return False
        q.append(now)
        # Keep memory bounded if many unique IPs ever appear
        if len(self._hits) > 256:
            stale = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
            for k in stale:
                del self._hits[k]
        return True


class AuditTrail:
    """RAM-only ring buffer of sensitive actions for observability without microSD wear."""

    def __init__(self, maxlen: int = 80) -> None:
        self._entries: Deque[Dict[str, Any]] = deque(maxlen=maxlen)

    def record(self, action: str, target: str = "", ok: bool = True, client_ip: str = "", detail: str = "") -> None:
        self._entries.appendleft(
            {
                "ts": datetime.now(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                "action": action,
                "target": target,
                "ok": ok,
                "ip": client_ip,
                "detail": redact_secrets(detail)[:200],
            }
        )

    def recent(self, limit: int = 30) -> List[Dict[str, Any]]:
        return list(self._entries)[: max(1, min(limit, 80))]


CHAT_LIMITER = SlidingWindowRateLimiter(max_requests=25, window_sec=60.0)
ACTION_LIMITER = SlidingWindowRateLimiter(max_requests=40, window_sec=60.0)
AUDIT_LOG = AuditTrail(maxlen=80)
