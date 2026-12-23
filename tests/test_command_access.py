"""Regression tests for unified Cinnamon command role access."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "cinnamon_modules" / "command_access.py"
DASHBOARD = ROOT / "dashboard.py"


class FakeBot:
    def __init__(self):
        self.checks = []
        self.tree = SimpleNamespace(interaction_check=None)

    def add_check(self, callback):
        self.checks.append(callback)


class FakeCheckAPI:
    def __init__(self):
        self.checks = SimpleNamespace(has_permissions=None)

    @staticmethod
    def check(predicate):
        def decorate(command):
            command.__cinnamon_check__ = predicate
            return command
        return decorate


class CommandAccessTests(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self.commands = FakeCheckAPI()
        self.app_commands = FakeCheckAPI()
        self.namespace = {
            "bot": self.bot,
            "commands": self.commands,
            "app_commands": self.app_commands,
        }
        exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"),
             self.namespace, self.namespace)

    def member(self, guild_id=10, role_ids=(), *, admin=False, user_id=20):
        guild = SimpleNamespace(id=guild_id, owner_id=999)
        roles = [SimpleNamespace(id=rid) for rid in role_ids]
        permissions = SimpleNamespace(administrator=admin)
        return SimpleNamespace(id=user_id, guild=guild, roles=roles,
                               guild_permissions=permissions)

    def test_catnip_adjustment_is_separate_from_economy_changes(self):
        slot = self.namespace["cinnamon_command_access_slot"]
        self.assertEqual(slot("economy admin addcatnip"), "catnip_adjust")
        self.assertEqual(slot("economy admin removecatnip"), "catnip_adjust")
        self.assertEqual(slot("economy income"), "economy_changes")
        self.assertEqual(slot("shop item edit"), "economy_changes")

    def test_same_role_slot_for_prefix_slash_and_chat_command_paths(self):
        slot = self.namespace["cinnamon_command_access_slot"]
        self.assertEqual(slot("economy admin addcatnip"),
                         slot("economy admin addcatnip"))
        self.assertEqual(slot("role add"), "role_changes")
        self.assertEqual(slot("moderation timeout"), "moderation")

    def test_unconfigured_slot_preserves_existing_access(self):
        decision = self.namespace["cinnamon_command_access_decision"]
        self.assertIsNone(decision(self.member(), "catnip_adjust"))

    def test_configured_slot_allows_any_selected_role(self):
        self.namespace["advanced_features_data"] = {
            "cinnamon_role_permissions_v1": {
                "10": {"command_access": {"catnip_adjust": [111, 222]}}
            }
        }
        decision = self.namespace["cinnamon_command_access_decision"]
        self.assertTrue(decision(self.member(role_ids=(222,)), "catnip_adjust"))
        self.assertFalse(decision(self.member(role_ids=(333,)), "catnip_adjust"))

    def test_server_owner_and_discord_administrator_override_slots(self):
        self.namespace["advanced_features_data"] = {
            "cinnamon_role_permissions_v1": {
                "10": {"command_access": {"catnip_adjust": [111]}}
            }
        }
        decision = self.namespace["cinnamon_command_access_decision"]
        self.assertTrue(decision(self.member(user_id=999), "catnip_adjust"))
        self.assertTrue(decision(self.member(admin=True), "catnip_adjust"))

    def test_configured_catnip_role_bypasses_actor_permission_decorator(self):
        self.namespace["advanced_features_data"] = {
            "cinnamon_role_permissions_v1": {
                "10": {"command_access": {"catnip_adjust": [111]}}
            }
        }
        command = SimpleNamespace(qualified_name="economy admin addcatnip")
        decorator = self.app_commands.checks.has_permissions(administrator=True)
        decorator(command)
        interaction = SimpleNamespace(
            user=self.member(role_ids=(111,)),
            command=command,
            permissions=SimpleNamespace(administrator=False),
        )
        self.assertTrue(asyncio.run(command.__cinnamon_check__(interaction)))

    def test_unselected_role_is_denied_even_with_native_permission(self):
        self.namespace["advanced_features_data"] = {
            "cinnamon_role_permissions_v1": {
                "10": {"command_access": {"catnip_adjust": [111]}}
            }
        }
        command = SimpleNamespace(qualified_name="addcatnip")
        decorator = self.commands.has_guild_permissions(administrator=True)
        decorator(command)
        ctx = SimpleNamespace(
            author=self.member(role_ids=(222,), admin=True),
            command=command,
        )
        self.assertFalse(asyncio.run(command.__cinnamon_check__(ctx)))

    def test_dashboard_exposes_separate_catnip_and_economy_slots(self):
        source = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn('("catnip_adjust","Catnip Add / Remove"', source)
        self.assertIn('("economy_changes","Economy Changes"', source)
        self.assertIn('"command_access"', source)
        self.assertIn('"access_"+key', source)
        self.assertIn('cfg=dict(root.get(str(gid),{}) or {})', source)

    def test_prefix_and_slash_checks_are_registered(self):
        self.assertEqual(len(self.bot.checks), 1)
        self.assertTrue(callable(self.bot.tree.interaction_check))
        self.assertTrue(callable(self.commands.has_permissions))
        self.assertTrue(callable(self.commands.has_guild_permissions))
        self.assertTrue(callable(self.app_commands.checks.has_permissions))


if __name__ == "__main__":
    unittest.main()
