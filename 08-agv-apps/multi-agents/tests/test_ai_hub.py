"""Automated unit tests for OrbitPi AI Engine Pro v4 (Security, Circuit Breaker, Router, Container Alias)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.docker_client import find_container_in_text
from app.orchestrator import ProviderCircuitBreaker, _build_messages, route_deterministic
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


if __name__ == "__main__":
    unittest.main()
