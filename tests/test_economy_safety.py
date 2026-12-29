"""Regression tests for cancellation-safe locks and durable progression rewards."""
import ast
import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]


def extract_function(path, name, namespace):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    node = next(
        item for item in tree.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
    )
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


class EconomySafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_market_lock_cancellation_releases_only_locks_acquired_here(self):
        namespace = {"asyncio": asyncio}
        acquire = extract_function(ROOT / "cinnamon_modules/economy_marketplace.py", "_market_acquire", namespace)
        release = extract_function(ROOT / "cinnamon_modules/economy_marketplace.py", "_market_release", namespace)

        first = asyncio.Lock()
        second = asyncio.Lock()
        await second.acquire()
        locks = [first, second]
        task = asyncio.create_task(acquire(locks))
        while not first.locked():
            await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

        self.assertFalse(first.locked())
        self.assertTrue(second.locked())
        release(locks)
        self.assertTrue(second.locked())
        second.release()

    async def test_level_reward_claim_rolls_back_and_can_retry_after_storage_failure(self):
        balances = {(1, 7): 20}
        claims = {}
        save_state = {"ok": False}

        async def save():
            if not save_state["ok"]:
                raise OSError("storage unavailable")
            return True

        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "ECONOMY_LEVEL_REWARDS": {2: 100, 5: 300},
            "economy_level_rewards_claimed": claims,
            "economy_balances": balances,
            "economy_balance": lambda guild_id, user_id: balances.get((int(guild_id), int(user_id)), 1000),
            "economy_level_reward_claimed": lambda guild_id, user_id, level: int(level) in claims.get((int(guild_id), int(user_id)), []),
            "mark_economy_level_reward_claimed": lambda guild_id, user_id, level: claims.setdefault((int(guild_id), int(user_id)), []).append(int(level)),
            "bd_save_data": save,
        }
        claim = extract_function(ROOT / "cinnamon_modules/levels_games.py", "_claim_level_rewards", namespace)
        failed = await claim(1, 7, 5)
        self.assertEqual(failed, (0, []))
        self.assertEqual(balances[(1, 7)], 20)
        self.assertEqual(claims, {})

        save_state["ok"] = True
        success = await claim(1, 7, 5)
        self.assertEqual(success, (400, [2, 5]))
        self.assertEqual(balances[(1, 7)], 420)
        self.assertEqual(set(claims[(1, 7)]), {2, 5})

    async def test_concurrent_level_reward_claims_pay_only_once(self):
        balances = {(1, 7): 20}
        claims = {}

        async def save():
            await asyncio.sleep(0)
            return True

        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "ECONOMY_LEVEL_REWARDS": {2: 100},
            "economy_level_rewards_claimed": claims,
            "economy_balances": balances,
            "economy_balance": lambda guild_id, user_id: balances.get((int(guild_id), int(user_id)), 1000),
            "economy_level_reward_claimed": lambda guild_id, user_id, level: int(level) in claims.get((int(guild_id), int(user_id)), []),
            "mark_economy_level_reward_claimed": lambda guild_id, user_id, level: claims.setdefault((int(guild_id), int(user_id)), []).append(int(level)),
            "bd_save_data": save,
        }
        claim = extract_function(ROOT / "cinnamon_modules/levels_games.py", "_claim_level_rewards", namespace)
        results = await asyncio.gather(claim(1, 7, 2), claim(1, 7, 2))
        self.assertEqual(sorted(result[0] for result in results), [0, 100])
        self.assertEqual(balances[(1, 7)], 120)
        self.assertEqual(claims[(1, 7)], [2])

    async def test_market_transaction_rolls_back_when_storage_raises(self):
        balances = {(1, 7): 900}
        inventory = {7: {"tuna": 2}}
        records = {"listing": {"status": "active"}}

        async def broken_save():
            raise OSError("storage unavailable")

        namespace = {
            "bd_save_data": broken_save,
            "economy_balances": balances,
            "economy_inventory_for": lambda guild_id, user_id: inventory.setdefault(int(user_id), {}),
            "log": SimpleNamespace(exception=lambda *args, **kwargs: None),
        }
        persist = extract_function(
            ROOT / "cinnamon_modules/economy_marketplace.py",
            "_market_persist_or_rollback",
            namespace,
        )
        inventory[7]["tuna"] = 0
        balances[(1, 7)] = 100
        records["listing"]["status"] = "sold"
        saved = await persist(
            1,
            {7: (900, {"tuna": 2})},
            records,
            {"listing": {"status": "active"}},
        )

        self.assertFalse(saved)
        self.assertEqual(balances[(1, 7)], 900)
        self.assertEqual(inventory[7], {"tuna": 2})
        self.assertEqual(records["listing"]["status"], "active")

    async def test_legacy_repair_rod_recipe_is_retired(self):
        namespace = {"CRAFTING_RECIPES": {}}
        craft = extract_function(ROOT / "cinnamon_modules/advanced_economy.py", "craft_item", namespace)
        ok, message = await craft(1, SimpleNamespace(id=7), "repair_rod", 1)
        self.assertFalse(ok)
        self.assertIn("don't know that recipe", message)
    async def test_mystery_box_pools_reject_missing_items_and_malformed_weights(self):
        namespace = {
            "ADVANCED_FEATURES": {
                "custom_box_rewards": {
                    "1:common": {"items": ["custom_item", "missing_item"], "disabled_items": ["base_item"]}
                }
            },
            "BOX_TIERS": {"common": {"items": ["base_item", "base_two"], "materials": []}},
            "BOX_RARE_ITEM_POOL": [],
            "ECONOMY_ITEMS": {
                "base_item": {"name": "Base"},
                "base_two": {"name": "Base Two"},
                "custom_item": {"name": "Custom"},
            },
            "random": SimpleNamespace(choices=lambda population, weights, k: [population[0]]),
        }
        path = ROOT / "cinnamon_modules" / "advanced_economy.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        wanted = {"_box_custom_config", "_box_reward_pool", "_weighted_box_choice"}
        nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in wanted]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)
        pool = namespace["_box_reward_pool"]
        self.assertEqual(pool(1, "common", "items"), ["base_two", "custom_item"])
        namespace["ADVANCED_FEATURES"]["custom_box_rewards"]["1:common"] = "malformed"
        self.assertEqual(pool(1, "common", "items"), ["base_item", "base_two"])
        namespace["ADVANCED_FEATURES"]["custom_box_rewards"] = "malformed"
        self.assertEqual(pool(1, "common", "items"), ["base_item", "base_two"])
        choose = namespace["_weighted_box_choice"]
        self.assertEqual(choose(["rare_item", "common_item"], {"rare_item": "bad"}), "common_item")
        self.assertIsNone(choose(["rare_item"], {"rare_item": "bad"}))

    async def test_malformed_recipe_references_and_fractional_quantities_are_rejected(self):
        inventory = {"wood": 3}
        async def save():
            raise AssertionError("malformed recipe must not reach persistence")
        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "economy_inventory_for": lambda guild_id, user_id: inventory,
            "CRAFTING_RECIPES": {
                "missing": {"ingredients": {"missing_item": 1}, "output": "plank", "name": "Missing"},
                "fractional": {"ingredients": {"wood": 1.5}, "output": "plank", "name": "Fractional"},
                "valid": {"ingredients": {"wood": 1}, "output": "plank", "name": "Valid"},
            },
            "ECONOMY_ITEMS": {
                "wood": {"name": "Wood", "emoji": "🪵"},
                "plank": {"name": "Plank", "emoji": "🪵", "max_per_person": 0},
            },
            "ADVANCED_FEATURES": {},
            "_af_key": lambda guild_id, user_id: f"{guild_id}:{user_id}",
            "bd_save_data": save,
        }
        craft = extract_function(ROOT / "cinnamon_modules/advanced_economy.py", "craft_item", namespace)
        before = dict(inventory)
        ok, message = await craft(1, SimpleNamespace(id=7), "missing", 1)
        self.assertFalse(ok)
        self.assertIn("misconfigured", message.lower())
        ok, message = await craft(1, SimpleNamespace(id=7), "fractional", 1)
        self.assertFalse(ok)
        self.assertIn("misconfigured", message.lower())
        ok, message = await craft(1, SimpleNamespace(id=7), "valid", 1.5)
        self.assertFalse(ok)
        self.assertIn("whole number", message.lower())
        self.assertEqual(inventory, before)

    async def test_generic_craft_rolls_back_when_storage_raises(self):
        inventory = {"wood": 3, "stone": 2}
        crafted = {}

        async def broken_save():
            raise OSError("storage unavailable")

        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "economy_inventory_for": lambda guild_id, user_id: inventory,
            "CRAFTING_RECIPES": {"test": {"ingredients": {"wood": 2, "stone": 1}, "output": "plank", "name": "Test Plank"}},
            "ECONOMY_ITEMS": {
                "wood": {"name": "Wood", "emoji": "🪵"},
                "stone": {"name": "Stone", "emoji": "🪨"},
                "plank": {"name": "Plank", "emoji": "🪵", "max_per_person": 0},
            },
            "ADVANCED_FEATURES": {"crafted_counts": crafted},
            "_af_key": lambda guild_id, user_id: f"{guild_id}:{user_id}",
            "bd_save_data": broken_save,
        }
        craft = extract_function(ROOT / "cinnamon_modules/advanced_economy.py", "craft_item", namespace)
        ok, message = await craft(1, SimpleNamespace(id=7), "test", 1)
        self.assertFalse(ok)
        self.assertIn("restored", message.lower())
        self.assertEqual(inventory, {"wood": 3, "stone": 2})
        self.assertEqual(crafted, {})

    async def test_achievement_reward_rolls_back_when_snapshot_is_not_saved(self):
        state = {"stats": {}, "unlocked": [], "secret_unlocked": [], "points": 0, "showcase": []}
        expected_state = copy.deepcopy(state)
        states = {(1, 7): state}
        balances = {(1, 7): 20}
        xp = {(1, 7): 5}

        async def failed_save():
            return False

        async def noop(*args, **kwargs):
            return None

        namespace = {
            "_ach_copy": copy,
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "SECRET_ACHIEVEMENTS": {},
            "ACHIEVEMENTS": {"first": {"catnip": 100, "xp": 50, "points": 2}},
            "_state": lambda guild_id, user_id: states.setdefault((int(guild_id), int(user_id)), {}),
            "_key": lambda guild_id, user_id: (int(guild_id), int(user_id)),
            "_achievement_guard": set(),
            "achievement_data": states,
            "economy_balances": balances,
            "economy_balance": lambda guild_id, user_id: balances.get((int(guild_id), int(user_id)), 0),
            "xp_data": xp,
            "bd_save_data": failed_save,
            "achievement_log": noop,
            "_assign_role": noop,
            "bot": SimpleNamespace(get_guild=lambda guild_id: None),
            "sync_level_roles": noop,
            "level_from_xp": lambda value: value,
        }
        unlock = extract_function(ROOT / "cinnamon_modules/achievements.py", "_unlock", namespace)
        ok = await unlock(1, 7, "first")

        self.assertFalse(ok)
        self.assertEqual(states[(1, 7)], expected_state)
        self.assertEqual(balances[(1, 7)], 20)
        self.assertEqual(xp[(1, 7)], 5)


    async def test_concurrent_admin_achievement_awards_pay_only_once(self):
        state = {"stats": {}, "unlocked": [], "secret_unlocked": [], "points": 0, "showcase": []}
        states = {(1, 7): state}
        balances = {(1, 7): 10}
        xp = {(1, 7): 0}

        async def save():
            await asyncio.sleep(0)
            return True

        async def noop(*args, **kwargs):
            return None

        namespace = {
            "_ach_copy": copy,
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "_achievement_guard": set(),
            "_state": lambda guild_id, user_id: states.setdefault((int(guild_id), int(user_id)), state),
            "_key": lambda guild_id, user_id: (int(guild_id), int(user_id)),
            "achievement_data": states,
            "economy_balances": balances,
            "economy_balance": lambda guild_id, user_id: balances.get((int(guild_id), int(user_id)), 0),
            "xp_data": xp,
            "ADMIN_ACHIEVEMENT": {"catnip": 100000, "xp": 50000, "role": None, "name": "Favourite"},
            "bd_save_data": save,
            "bot": SimpleNamespace(get_guild=lambda guild_id: None),
            "sync_level_roles": noop,
            "level_from_xp": lambda value: value,
            "_assign_role": noop,
            "achievement_log": noop,
        }
        award = extract_function(ROOT / "cinnamon_modules/achievements.py", "_unlock_custom_admin", namespace)
        results = await asyncio.gather(award(1, 7), award(1, 7))
        self.assertEqual(sum(bool(result) for result in results), 1)
        self.assertEqual(balances[(1, 7)], 100010)
        self.assertEqual(xp[(1, 7)], 50000)
        self.assertEqual(state["unlocked"].count("admin_favourite"), 1)

    async def test_concurrent_appeal_decisions_allow_only_one_winner(self):
        from datetime import datetime, timezone

        cfg = {"appeals": {"abc12345": {"user_id": 7, "status": "pending"}}}

        async def saved():
            await asyncio.sleep(0)
            return True

        namespace = {
            "_MC_LOCKS": {},
            "asyncio": asyncio,
            "_mc_root": lambda guild_id: cfg,
            "_mc_copy": copy,
            "_mc_time": SimpleNamespace(time=lambda: 1234),
            "bd_save_data": saved,
        }
        decide = extract_function(
            ROOT / "cinnamon_modules/moderation_controls.py",
            "_mc_decide_appeal",
            namespace,
        )
        results = await asyncio.gather(
            decide(1, "abc12345", "approved", 10),
            decide(1, "abc12345", "declined", 11),
        )

        self.assertEqual(sorted(result[0] for result in results), ["not_pending", "ok"])
        self.assertIn(cfg["appeals"]["abc12345"]["status"], {"approved", "declined"})
        self.assertIn(cfg["appeals"]["abc12345"]["reviewed_by"], {10, 11})

    async def test_season_xp_is_scoped_by_month_and_bounded_to_twelve_months(self):
        from datetime import datetime, timezone

        current = [datetime(2026, 11, 26, tzinfo=timezone.utc)]
        data = {}
        namespace = {
            "cinnamon_now": lambda: current[0],
            "advanced_features_data": data,
        }
        record = extract_function(
            ROOT / "cinnamon_modules/levels_games.py",
            "_record_season_xp",
            namespace,
        )
        record(1, 7, 20)
        record(1, 7, 30)
        self.assertEqual(data["leaderboard_seasons_v1"]["2026-11"]["1"]["7"], 50)

        for month in range(1, 14):
            current[0] = datetime(2025 + (month - 1) // 12, ((month - 1) % 12) + 1, 1, tzinfo=timezone.utc)
            record(1, 7, 1)
        self.assertLessEqual(len(data["leaderboard_seasons_v1"]), 12)

    def test_xp_anti_abuse_filters_bots_webhooks_and_prefix_commands(self):
        source = (ROOT / "cinnamon_modules/levels_games.py").read_text(encoding="utf-8")
        self.assertIn("message.author.bot", source)
        self.assertIn('getattr(message, "webhook_id", None)', source)
        self.assertIn('content.startswith("?")', source)
        self.assertIn("XP_COOLDOWN_SECONDS = 30", source)

    def test_temporary_role_mutations_share_a_guild_lock(self):
        source = (ROOT / "cinnamon_modules/general_moderation.py").read_text(encoding="utf-8")
        self.assertIn("_TEMP_ROLE_LOCKS", source)
        self.assertIn("@_temp_role_serialized", source)
        self.assertIn("async with lock:", source)

    async def test_temporary_role_save_converts_storage_exception_to_failure(self):
        async def broken_save():
            raise OSError("storage unavailable")
        namespace = {"bd_save_data": broken_save, "log": SimpleNamespace(exception=lambda *a, **k: None)}
        save = extract_function(ROOT / "cinnamon_modules/general_moderation.py", "_temp_role_save", namespace)
        self.assertFalse(await save())

    async def test_appeal_submissions_share_the_staff_decision_lock(self):
        namespace = {"_MC_LOCKS": {}, "asyncio": asyncio}
        decorate = extract_function(ROOT / "cinnamon_modules/moderation_controls.py", "_mc_submit_serialized", namespace)
        active = 0
        maximum = 0
        async def fake_submit(interaction, guild_id, details):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            await asyncio.sleep(0)
            active -= 1
        wrapped = decorate(fake_submit)
        dm_interaction = SimpleNamespace(guild=None)
        await asyncio.gather(
            wrapped(dm_interaction, "1", "appeal details"),
            wrapped(dm_interaction, "1", "appeal details"),
        )
        self.assertEqual(maximum, 1)


if __name__ == "__main__":
    unittest.main()
