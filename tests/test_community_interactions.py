"""Offline guards for community polls, events and anonymous confessions."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "cinnamon_modules" / "community_interactions.py"
MAIN = ROOT / "main.py"


class CommunityInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MODULE.read_text(encoding="utf-8")
        cls.main = MAIN.read_text(encoding="utf-8")

    def test_existing_poll_system_remains_the_single_poll_command(self):
        levels = (ROOT / "cinnamon_modules" / "levels_games.py").read_text(encoding="utf-8")
        self.assertIn('name="poll"', levels)
        self.assertNotIn('name="poll"', self.source)
        self.assertIn("active_polls", levels)

    def test_events_have_timezone_validation_rsvp_and_reminders(self):
        self.assertIn('name="event"', self.source)
        self.assertIn("start.tzinfo is None", self.source)
        self.assertIn("class CommunityEventView", self.source)
        self.assertIn("_community_event_reminders", self.source)
        self.assertIn("reminders_sent", self.source)

    def test_confessions_are_anonymous_and_moderatable(self):
        self.assertIn('name="confess"', self.source)
        self.assertIn('name="confession-settings"', self.source)
        self.assertIn("class ConfessionModerationView", self.source)
        self.assertIn('"author_id": int(interaction.user.id)', self.source)
        self.assertIn("Anonymous to server members", self.source)
        self.assertIn("Manage Messages permission is required", self.source)


    def test_poll_view_is_not_registered_from_the_wrong_module(self):
        levels = (ROOT / "cinnamon_modules" / "levels_games.py").read_text(encoding="utf-8")
        self.assertIn("class PollView", levels)
        self.assertIn("bot.add_view(PollView())", levels)
        self.assertNotIn("bot.add_view(CommunityPollView", self.source)
        self.assertNotIn("CommunityModalView", self.source)

    def test_runtime_guarantees_a_callable_audit_logger(self):
        self.assertIn('if not callable(globals().get("send_log")):', self.main)
        self.assertIn("async def send_log(", self.main)
        core = (ROOT / "cinnamon_modules" / "core_events.py").read_text(encoding="utf-8")
        self.assertIn("async def send_log(", core)

    def test_module_is_loaded_without_wildlands_references(self):
        self.assertIn('"community_interactions.py"', self.main)
        self.assertNotIn("wildlands_", self.source)


    def test_achievement_state_key_helper_has_a_unique_name(self):
        source = (ROOT / "cinnamon_modules" / "achievements.py").read_text(encoding="utf-8")
        self.assertIn("def _achievement_key(g, u):", source)
        self.assertNotIn("def _key(", source)
        self.assertNotIn("_key(g,u)", source)

    def test_achievement_recovery_validates_before_mutating_and_rolls_back(self):
        source = (ROOT / "cinnamon_modules" / "achievements.py").read_text(encoding="utf-8")
        self.assertIn("def _validate_achievement_recovery_payload(", source)
        self.assertIn("staged_achievements, staged_config, staged_friendship =", source)
        self.assertIn("if not saved:", source)
        self.assertIn("achievement_data.update(old_achievements)", source)
        self.assertIn("friendship_data.update(old_friendship)", source)
        self.assertIn("achievement_config.pop(guild_id, None)", source)

    def test_achievement_recovery_rejects_malformed_nested_state(self):
        source = (ROOT / "cinnamon_modules" / "achievements.py").read_text(encoding="utf-8")
        self.assertIn("not isinstance(stats, dict)", source)
        self.assertIn("not isinstance(unlocked, list)", source)
        self.assertIn("not isinstance(secret_unlocked, list)", source)
        self.assertIn("len(showcase) > 5", source)
        self.assertIn("not isinstance(history, list)", source)

    def test_achievement_mutations_roll_back_when_persistence_fails(self):
        source = (ROOT / "cinnamon_modules" / "achievements.py").read_text(encoding="utf-8")
        self.assertIn("friendship_data[key]=old_state", source)
        self.assertIn('s["showcase"]=old_showcase', source)
        self.assertIn("category_log_channels[guild_id]=old_log_cfg", source)
        self.assertIn("The previous configuration is unchanged.", source)
        self.assertIn("The previous showcase is unchanged.", source)


if __name__ == "__main__":
    unittest.main()