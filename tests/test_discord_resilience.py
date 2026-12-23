"""Discord retry policy regression tests; no network or discord.py required."""
import types
import unittest

from cinnamon_modules.discord_resilience import (
    discord_retry_delay,
    is_permanent_discord_http_error,
)


class DiscordRetryPolicyTests(unittest.TestCase):
    def error(self, status, text="", headers=None):
        response = types.SimpleNamespace(headers=headers or {})
        return types.SimpleNamespace(status=status, text=text, response=response)

    def test_retry_after_header_takes_precedence(self):
        exc = self.error(429, headers={"Retry-After": "12.5"})
        self.assertEqual(discord_retry_delay(exc, default=1800), 14)

    def test_retry_after_json_body_is_respected(self):
        exc = self.error(429, '{"message":"rate limited","retry_after":64.57,"global":true}')
        self.assertEqual(discord_retry_delay(exc, default=1800), 66)

    def test_reset_after_header_is_supported(self):
        exc = self.error(429, headers={"X-RateLimit-Reset-After": "4.2"})
        self.assertEqual(discord_retry_delay(exc, default=1800), 6)

    def test_cloudflare_block_without_metadata_uses_long_cooldown(self):
        exc = self.error(
            429,
            "You are being blocked from accessing our API temporarily due to exceeding global rate limits.",
        )
        self.assertEqual(discord_retry_delay(exc, default=1800), 3601)

    def test_delay_is_capped(self):
        exc = self.error(429, headers={"Retry-After": "999999"})
        self.assertEqual(discord_retry_delay(exc, max_delay=7200), 7200)

    def test_permanent_client_errors_are_not_retried(self):
        for status in (400, 401, 403, 404):
            with self.subTest(status=status):
                self.assertTrue(is_permanent_discord_http_error(self.error(status)))

    def test_rate_limit_and_server_errors_are_retryable(self):
        self.assertFalse(is_permanent_discord_http_error(self.error(429)))
        self.assertFalse(is_permanent_discord_http_error(self.error(500)))


if __name__ == "__main__":
    unittest.main()
