"""Automated unit tests for OrbitPi AI Engine Pro v4 (Security, Circuit Breaker, Router, Container Alias)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import HubConfig
from app.docker_client import find_container_in_text
from app.memory_store import MemoryStore
from app.orchestrator import (
    ProviderCircuitBreaker,
    _build_candidates,
    _build_messages,
    extract_memory_command,
    get_provider_status,
    route_deterministic,
)
from app.security import AuditTrail, SlidingWindowRateLimiter, redact_secrets


class TestSecurityGuardrails(unittest.TestCase):
    def test_redact_secrets_masks_keys_tokens_and_cookies(self):
        sample = (
            "GEMINI_API_KEY=AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234 "
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 "
            "NVIDIA_API_KEY=nvapi-1234567890abcdef1234 "
            "c_user=100012345678; xs=42%3Asecretcookie12345 "
            "TG=123456789:AAH1234567890abcdefghijklmnopqrstuvwxyz"
        )
        redacted = redact_secrets(sample)
        self.assertNotIn("AIzaSy", redacted)
        self.assertNotIn("eyJhbGci", redacted)
        self.assertNotIn("nvapi-", redacted)
        self.assertNotIn("100012345678", redacted)
        self.assertNotIn("secretcookie", redacted)
        self.assertNotIn("AAH1234567890", redacted)
        self.assertIn("[REDACTED", redacted)

    def test_rate_limiter_enforces_window(self):
        rl = SlidingWindowRateLimiter(max_requests=3, window_sec=60.0)
        self.assertTrue(rl.allow("10.0.0.1"))
        self.assertTrue(rl.allow("10.0.0.1"))
        self.assertTrue(rl.allow("10.0.0.1"))
        self.assertFalse(rl.allow("10.0.0.1"))
        self.assertTrue(rl.allow("10.0.0.2"))

    def test_audit_trail_redacts_and_bounds(self):
        audit = AuditTrail(maxlen=5)
        audit.record("docker.restart", target="orbit-gold-bot", ok=True, client_ip="127.0.0.1", detail="token=secret12345678")
        rows = audit.recent(10)
        self.assertEqual(len(rows), 1)
        self.assertNotIn("secret12345678", rows[0]["detail"])


class TestOrchestratorAndRouter(unittest.TestCase):
    def test_direct_mode_for_general_question(self):
        self.assertEqual(route_deterministic("ช่วยเขียนสูตร Excel หาค่าเฉลี่ยให้หน่อย"), [])

    def test_diagnostic_log_routes_to_system(self):
        targets = route_deterministic("เช็ก error ใน log ของ orbit-gold-bot หน่อย")
        self.assertIn("system", targets)
        self.assertEqual(find_container_in_text("เช็ก error ใน log ของ orbit-gold-bot หน่อย"), "orbit-gold-bot")
        self.assertEqual(find_container_in_text("รีสตาร์ท n8n ให้หน่อย"), "orbit-n8n")

    def test_circuit_breaker_trips_and_recovers(self):
        cb = ProviderCircuitBreaker(threshold=2, cooldown_sec=60.0)
        self.assertFalse(cb.is_open("gemini"))
        self.assertFalse(cb.record_failure("gemini"))
        self.assertTrue(cb.record_failure("gemini"))  # tripped!
        self.assertTrue(cb.is_open("gemini"))
        cb.record_success("gemini", latency_ms=420)
        self.assertFalse(cb.is_open("gemini"))
        self.assertEqual(cb.snapshot("gemini")["last_ms"], 420)

    def test_multi_role_messages_isolate_untrusted_data(self):
        msgs = _build_messages("เช็กสถานะ", [], history=[{"user": "สวัสดี", "assistant": "ครับ"}])
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("Prompt Injection", msgs[0]["content"])
        self.assertEqual(msgs[-1]["role"], "user")

    def test_memory_command_and_web_routing(self):
        self.assertEqual(extract_memory_command("จำไว้ว่า ร้านเปิด 08:00 น."), "ร้านเปิด 08:00 น.")
        self.assertEqual(extract_memory_command("Remember that I prefer concise bullets"), "I prefer concise bullets")
        self.assertIsNone(extract_memory_command("วันนี้ยอดขายเท่าไหร่"))
        self.assertIn("web", route_deterministic("ค้นเว็บ ราคาทองโลกวันนี้"))

    def test_local_gpu_provider_in_candidates_and_status(self):
        cfg = HubConfig(
            nvidia_api_key="nvapi-test1234567890",
            local_llm_base_url="http://100.64.0.10:11434/v1",
            local_llm_model="qwen2.5:14b",
        )
        cands = _build_candidates(cfg, None)
        self.assertEqual(cands[0], ("local", "qwen2.5:14b"))
        st = get_provider_status(cfg)
        self.assertTrue(st["providers"]["local"]["configured"])
        self.assertTrue(any(o["provider"] == "local" for o in st["options"]))


class TestMemoryStoreAndAnalytics(unittest.TestCase):
    def test_fts5_memory_add_search_redact_delete(self):
        with tempfile.TemporaryDirectory() as td:
            store = MemoryStore(Path(td) / "mem.sqlite")
            m1 = store.add_memory("เวลาเปิดร้านกาแฟ 08:00 น. และ token=secret12345678", category="shop", tags="pos")
            self.assertNotIn("secret12345678", m1["content"])
            self.assertIn("[REDACTED]", m1["content"])

            store.add_memory("Prefer Ollama qwen2.5 on Tailscale RTX PC", category="ai", tags="gpu")
            hits_en = store.search_memories("Ollama Tailscale", limit=3)
            self.assertTrue(any("Ollama" in h["content"] for h in hits_en))
            hits_th = store.search_memories("ร้านกาแฟเปิดกี่โมง", limit=3)
            self.assertTrue(any("08:00" in h["content"] for h in hits_th))

            self.assertTrue(store.delete_memory(m1["id"]))
            self.assertEqual(len(store.list_memories()), 1)

    def test_trace_recording_rating_and_analytics(self):
        with tempfile.TemporaryDirectory() as td:
            store = MemoryStore(Path(td) / "traces.sqlite")
            t1 = store.record_trace("nvidia", "nemotron", ["System & Docker Agent"], 850, "เช็กเครื่อง")
            t2 = store.record_trace("gemini", "gemini-3.5-flash", [], 420, "สวัสดี")
            self.assertTrue(store.rate_trace(t1, 1))
            self.assertTrue(store.rate_trace(t2, -1))
            summary = store.get_analytics_summary()
            self.assertEqual(summary["total_turns"], 2)
            self.assertEqual(summary["thumbs_up"], 1)
            self.assertEqual(summary["thumbs_down"], 1)
            self.assertEqual(summary["approval_pct"], 50.0)
            self.assertEqual(len(summary["by_provider"]), 2)


if __name__ == "__main__":
    unittest.main()
