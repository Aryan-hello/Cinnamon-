"""Offline mood pricing and Hangry Games persistence tests, without Discord login."""
import ast
import asyncio
import hashlib
import time
import unittest
from pathlib import Path
from types import SimpleNamespace


BASE = Path(__file__).resolve().parents[1] / "cinnamon_modules"


def extract(path, names, ns):
    tree = ast.parse((BASE / path).read_text(encoding="utf-8"))
    selected = [node for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name in names]
    exec(compile(ast.Module(body=selected, type_ignores=[]), path, "exec"), ns)
    return ns


class MoodRulesTests(unittest.TestCase):
    def setup_mood(self):
        ns = {"advanced_features_data": {}, "time": time,
              "_cm_hashlib": hashlib, "random": __import__("random")}
        return extract("cinnamon_moods.py", {
            "_cm_root", "_cm_state", "_cm_member", "_cm_tier",
            "_cm_adjust", "_cm_naughty", "_cm_price", "_cm_fishing_bonus",
        }, ns)

    def test_base_discount_surcharge_and_naughty_expiry(self):
        ns = self.setup_mood()
        price = ns["_cm_price"]
        self.assertEqual(price(1, 10, "tuna", 1000), 1000)
        self.assertEqual(ns["_cm_fishing_bonus"](1), 0)
        ns["_cm_adjust"](1, 60)
        self.assertIn(price(1, 10, "tuna", 1000), {750, 900})
        self.assertEqual(price(1, 10, "tuna", 1000), price(1, 10, "tuna", 1000))
        self.assertEqual(ns["_cm_fishing_bonus"](1), 1)
        ns["_cm_adjust"](1, -120)
        self.assertEqual(price(1, 10, "tuna", 1000), 1200)
        self.assertLess(ns["_cm_fishing_bonus"](1), 0)
        ns["_cm_member"](1, 10)["naughty_until"] = time.time() + 1800
        self.assertEqual(price(1, 10, "tuna", 1000), 2200)
        ns["_cm_member"](1, 10)["naughty_until"] = time.time() - 1
        self.assertEqual(price(1, 10, "tuna", 1000), 1200)
        self.assertEqual(price(1, 10, "freebie", 0), 0)

    def test_mood_recovers_toward_normal_after_inactivity(self):
        ns = self.setup_mood()
        ns["_cm_adjust"](3, -60)
        state = ns["_cm_state"](3)
        state["updated"] -= 12 * 1800
        self.assertEqual(ns["_cm_tier"](3), "normal")
        self.assertGreaterEqual(state["score"], 0)


class HangryGameBudgetTests(unittest.TestCase):
    def test_legacy_saved_stats_remain_compatible(self):
        ns = extract("hangry_games.py", {"_hg_decode_scheduled", "_hg_decode", "_hg_encode"}, {})
        legacy = {"game_counts": {"1": 22},
                  "win_counts": {"1:10": 4},
                  "kill_counts": {},
                  "played_counts": {},
                  "log_channels": {"1": 42},
                  "log_enabled": {"1": True}}
        decoded = ns["_hg_decode"](legacy)
        self.assertEqual(decoded["game_counts"][1], 22)
        self.assertEqual(decoded["budget_records"], {})
        decoded["budget_records"][(1, 10)] = {"week": "2026-W44", "spent": 12000}
        decoded["host_records"][(1, 10)] = {"week": "2026-W44", "completed": 5, "bonus": 500}
        encoded = ns["_hg_encode"](decoded)
        decoded_again = ns["_hg_decode"](encoded)
        self.assertEqual(decoded_again["win_counts"][(1, 10)], 4)
        self.assertEqual(decoded_again["budget_records"][(1, 10)]["spent"], 12000)
        self.assertEqual(decoded_again["host_records"][(1, 10)]["completed"], 5)
        scheduled = {
            "guild_id": 1, "channel_id": 77, "role_id": 88,
            "host_id": 10, "sponsor_id": 10, "catnip_prize": 2000,
            "run_at": 1800000000.0, "source_id": 99, "status": "scheduled",
            "budget_reserved": False, "budget_week": None,
            "budget_refunded": False, "recovery_notified": False,
        }
        decoded_again["scheduled_games"][77] = scheduled
        roundtrip = ns["_hg_decode"](ns["_hg_encode"](decoded_again))
        self.assertEqual(roundtrip["scheduled_games"][77], scheduled)

        invalid = dict(scheduled, run_at=True)
        invalid_reservation = dict(scheduled, budget_reserved=True, budget_week="2026-W51")
        decoded_invalid = ns["_hg_decode_scheduled"]({
            "77": scheduled, "78": invalid, "79": invalid_reservation})
        self.assertEqual(set(decoded_invalid), {77})
        launching = dict(scheduled, status="launching", budget_reserved=True,
                          budget_week="2026-W51")
        decoded_launching = ns["_hg_decode_scheduled"]({"80": launching})
        self.assertTrue(decoded_launching[80]["budget_reserved"])
        self.assertEqual(decoded_launching[80]["budget_week"], "2026-W51")

    def test_budget_reservation_refund_and_host_bonus(self):
        tree = ast.parse((BASE / "hangry_games.py").read_text())
        cog_tree = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HangryGamesCog")
        keep = {"_week", "_budget_limit", "_budget_record", "_host_record",
                "_reserve_budget", "_refund_budget", "_host_completed"}
        methods = [n for n in cog_tree.body
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and n.name in keep]
        fake_class = ast.ClassDef(name="FakeCog", bases=[], keywords=[], body=methods, decorator_list=[])
        ast.fix_missing_locations(fake_class)
        ns = {"asyncio": asyncio, "datetime": __import__("datetime"),
              "random": SimpleNamespace(random=lambda: 0.0, randint=lambda a, b: 400)}
        exec(compile(ast.Module(body=[fake_class], type_ignores=[]), "hangry", "exec"), ns)
        cog = ns["FakeCog"]()
        cog.budget_records = {}
        cog.host_records = {}
        cog.budget_lock = asyncio.Lock()
        saved = []
        async def save():
            saved.append(True)
        cog._save = save
        guild = SimpleNamespace(id=55)
        sponsor = SimpleNamespace(id=77, guild_permissions=SimpleNamespace(
            administrator=False, moderate_members=False, manage_messages=True))

        async def check():
            self.assertIsNone(await cog._reserve_budget(guild, sponsor, 12000))
            self.assertEqual(cog._budget_record(55, 77)["spent"], 12000)
            self.assertIn("8,000", await cog._reserve_budget(guild, sponsor, 9000))
            self.assertEqual(cog._budget_record(55, 77)["spent"], 12000)
            await cog._refund_budget(55, 77, 12000, cog._week())
            self.assertEqual(cog._budget_record(55, 77)["spent"], 0)
            for i in range(4):
                completed, bonus = await cog._host_completed(55, 77)
                self.assertEqual(bonus, 0)
            completed, bonus = await cog._host_completed(55, 77)
            self.assertEqual((completed, bonus), (5, 400))
            self.assertEqual(cog._host_record(55, 77)["bonus"], 400)
            self.assertGreater(len(saved), 5)
        asyncio.run(check())

    def test_budget_permissions_and_lobby_signatures(self):
        source = (BASE / "hangry_games.py").read_text()
        tree = ast.parse(source)
        cog = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HangryGamesCog")
        method = next(n for n in cog.body if isinstance(n, ast.FunctionDef) and n.name == "_budget_limit")
        ns = {"staticmethod": staticmethod}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "budget", "exec"), ns)
        limit = ns["_budget_limit"]
        def member(**perms):
            p = dict(administrator=False, moderate_members=False, manage_messages=False)
            p.update(perms)
            return SimpleNamespace(guild_permissions=SimpleNamespace(**p))
        self.assertEqual(limit(member(manage_messages=True)), 20000)
        self.assertEqual(limit(member(moderate_members=True, manage_messages=True)), 30000)
        self.assertIsNone(limit(member(administrator=True)))
        self.assertEqual(limit(member()), 0)


    def test_log_recovery_never_moves_saved_game_counter_backwards(self):
        import re
        from collections import defaultdict

        tree = ast.parse((BASE / "hangry_games.py").read_text(encoding="utf-8"))
        cog_tree = next(n for n in tree.body
                        if isinstance(n, ast.ClassDef) and n.name == "HangryGamesCog")
        method = next(n for n in cog_tree.body
                      if isinstance(n, ast.AsyncFunctionDef) and n.name == "recover_from_log")
        fake_class = ast.ClassDef(name="FakeCog", bases=[], keywords=[],
                                  body=[method], decorator_list=[])
        ast.fix_missing_locations(fake_class)

        class FakeHTTPException(Exception):
            pass

        class FakeNotFound(FakeHTTPException):
            pass

        class FakeForbidden(FakeHTTPException):
            pass

        ns = {
            "re": re,
            "defaultdict": defaultdict,
            "discord": SimpleNamespace(Guild=object, HTTPException=FakeHTTPException,
                                       NotFound=FakeNotFound, Forbidden=FakeForbidden),
            "log": SimpleNamespace(warning=lambda *a, **k: None,
                                   error=lambda *a, **k: None),
        }
        exec(compile(ast.Module(body=[fake_class], type_ignores=[]), "hangry", "exec"), ns)
        cog = ns["FakeCog"]()
        saved = []
        async def save():
            saved.append(True)
        cog._save = save
        cog.hg_log_channels = {55: 99}
        cog.game_counts = {55: 500}
        cog.win_counts = {}

        class FakeChannel:
            title = "Hangry Games #499"
            async def history(self, limit=2000):
                yield SimpleNamespace(embeds=[SimpleNamespace(title=self.title, fields=[])])

        channel = FakeChannel()
        cog.bot = SimpleNamespace(get_channel=lambda channel_id: channel)
        guild = SimpleNamespace(id=55)

        async def check():
            recovered, wins = await cog.recover_from_log(guild)
            self.assertEqual((recovered, wins), (500, 0))
            self.assertEqual(cog.game_counts[55], 500)

            channel.title = "Hangry Games #505"
            recovered, wins = await cog.recover_from_log(guild)
            self.assertEqual((recovered, wins), (505, 0))
            self.assertEqual(cog.game_counts[55], 505)
            self.assertEqual(len(saved), 2)

        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
