import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FeedbackTests(unittest.TestCase):
    def test_theme_js_registers_feedback_header_footer_and_modal(self):
        src = (ROOT / "theme.js").read_text(encoding="utf-8")
        for token in (
            "initFeedbackWidget",
            "sga-fb-trigger",
            "sga-fb-footer-prompt",
            "https://sgalerts.com/api/feedback",
        ):
            self.assertIn(token, src)

    def test_feedback_worker_requires_admin_auth_for_reads_and_supports_telegram(self):
        src = (ROOT / "workers" / "sgalerts-feedback.js").read_text(encoding="utf-8")
        for token in (
            "FEEDBACK_ADMIN_KEY",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
            "isAuthorized(request, env)",
            "Unauthorized",
            "RATE_LIMIT_MAX",
            "MAX_DAILY_SUBMISSIONS",
            "AUTH_FAIL_MAX",
            "X-Content-Type-Options",
        ):
            self.assertIn(token, src)

    def test_reactions_worker_enforces_per_ip_rate_limit_and_security_headers(self):
        src = (ROOT / "workers" / "sgalerts-reactions.js").read_text(encoding="utf-8")
        for token in (
            "IP_RL_MAX",
            "IP_RL_WINDOW_SEC",
            "MAX_BODY_BYTES",
            "X-Content-Type-Options",
            "X-Frame-Options",
        ):
            self.assertIn(token, src)

    def test_feedback_admin_page_is_noindex_and_uses_session_storage(self):
        html = (ROOT / "feedback-admin.html").read_text(encoding="utf-8")
        self.assertIn('content="noindex, nofollow"', html)
        self.assertIn('data-no-feedback="1"', html)
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("sessionStorage.setItem", html)
        self.assertNotIn("localStorage.setItem", html)
