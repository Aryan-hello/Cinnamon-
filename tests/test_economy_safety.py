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


def extract_method(path, class_name, method_name, namespace):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    class_node = next(
        item for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == class_name
    )
    node = next(
        item for item in class_node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method_name
    )
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[method_name]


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

    async def test_malformed_craft_recipe_fails_closed_without_consuming_items(self):
        inventory = {"wood": 4}
        namespace = {
            "CRAFTING_RECIPES": {
                "broken": {"name": "Broken", "output": "plank", "ingredients": {"missing_item": 1}}
            },
            "ECONOMY_ITEMS": {"plank": {"name": "Plank"}},
        }
        craft = extract_function(ROOT / "cinnamon_modules/advanced_economy.py", "craft_item", namespace)
        ok, message = await craft(1, SimpleNamespace(id=7), "broken", 1)
        self.assertFalse(ok)
        self.assertIn("misconfigured", message.lower())
        self.assertEqual(inventory, {"wood": 4})

    async def test_black_market_rotation_filters_against_shared_catalogue_flags(self):
        namespace = {
            "random": __import__("random"),
            "_market_date": lambda: "2026-12-29",
            "ADVANCED_FEATURES": {},
            "BLACK_MARKET_POOL": ["legacy_item", "disabled_item"],
            "ECONOMY_ITEMS": {
                "legacy_item": {"name": "Legacy", "price": 1000},
                "disabled_item": {"name": "Disabled", "price": 1000, "black_market_enabled": False},
                "enabled_item": {"name": "Enabled", "price": 2000, "black_market_enabled": True},
            },
        }
        market = extract_function(ROOT / "cinnamon_modules/advanced_economy.py", "_market", namespace)
        stock = market(1)["stock"]
        self.assertIn("legacy_item", stock)
        self.assertIn("enabled_item", stock)
        self.assertNotIn("disabled_item", stock)

    async def test_mystery_box_pool_filters_missing_items_and_malformed_config(self):
        namespace = {
            "BOX_TIERS": {"common": {"items": ["base_item", "missing_item"]}},
            "ADVANCED_FEATURES": {
                "custom_box_rewards": {
                    "1:common": {"items": ["custom_item"], "disabled_items": ["base_item"]}
                }
            },
            "BOX_RARE_ITEM_POOL": [],
            "ECONOMY_ITEMS": {
                "base_item": {"name": "Base"},
                "custom_item": {"name": "Custom"},
            },
        }
        pool = extract_function(
            ROOT / "cinnamon_modules/advanced_economy.py", "_box_reward_pool", namespace
        )
        self.assertEqual(pool(1, "common", "items"), ["custom_item"])
        namespace["ADVANCED_FEATURES"]["custom_box_rewards"]["1:common"] = "malformed"
        self.assertEqual(pool(1, "common", "items"), ["base_item"])

    async def test_malformed_explicit_mystery_weight_is_not_given_a_default_chance(self):
        namespace = {"random": SimpleNamespace(choices=lambda population, weights, k: population[0])}
        choose = extract_function(
            ROOT / "cinnamon_modules/advanced_economy.py", "_weighted_box_choice", namespace
        )
        self.assertIsNone(choose(["rare_item"], {"rare_item": "not-a-number"}))
        self.assertEqual(choose(["rare_item"], {}), "rare_item")

    async def test_black_market_duplicate_interaction_is_processed_only_once(self):
        from types import SimpleNamespace as NS

        balances = {(1, 7): 500}
        inventory = {}
        listing = {"quantity": 1, "price": 200}
        market = {"stock": {"fish": listing}}
        purchases = {}
        responses = []

        async def saved():
            return True

        async def send_message(message, **kwargs):
            responses.append(message)

        async def guard(self, interaction):
            return True

        async def economy_log(*args, **kwargs):
            return None

        advanced = {"black_market_purchases": {}}
        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "_market": lambda guild_id: market,
            "ECONOMY_ITEMS": {"fish": {"name": "Fish", "emoji": "🐟", "black_market_enabled": True, "max_per_person": 0}},
            "BLACK_MARKET_POOL": ["fish"],
            "economy_balance": lambda guild_id, user_id: balances.get((guild_id, user_id), 0),
            "economy_balances": balances,
            "economy_inventory_for": lambda guild_id, user_id: inventory,
            "ADVANCED_FEATURES": advanced,
            "_af_key": lambda guild_id, user_id: f"{guild_id}:{user_id}",
            "bd_save_data": saved,
            "log": NS(exception=lambda *args, **kwargs: None),
            "economy_log": economy_log,
        }
        buy = extract_method(
            ROOT / "cinnamon_modules/advanced_economy.py", "BlackMarketView", "_buy", namespace
        )
        harness = NS(guild_id=1, user_id=7)
        harness._guard = guard.__get__(harness, NS)
        harness._buy = buy.__get__(harness, NS)
        interaction = NS(
            id=456,
            data={"values": ["fish"]},
            user=NS(id=7),
            response=NS(send_message=send_message),
        )

        await harness._buy(interaction)
        await harness._buy(interaction)

        self.assertEqual(balances[(1, 7)], 300)
        self.assertEqual(inventory, {"fish": 1})
        self.assertEqual(listing["quantity"], 0)
        self.assertEqual(advanced["black_market_purchases"]["1:7"], 1)
        self.assertEqual(advanced["black_market_purchase_receipts_v1"]["1"], ["456"])
        self.assertTrue(any("already processed" in message.lower() for message in responses))

    async def test_black_market_save_failure_restores_balance_inventory_stock_and_count(self):
        from types import SimpleNamespace as NS

        balances = {(1, 7): 500}
        inventory = {}
        listing = {"quantity": 2, "price": 200}
        market = {"stock": {"fish": listing}}
        purchases = {}
        responses = []

        async def failed_save():
            return False

        async def send_message(message, **kwargs):
            responses.append(message)

        async def guard(self, interaction):
            return True

        namespace = {
            "asyncio": asyncio,
            "_CINNAMON_SHOP_LOCKS": {},
            "_market": lambda guild_id: market,
            "ECONOMY_ITEMS": {"fish": {"name": "Fish", "emoji": "🐟", "black_market_enabled": True, "max_per_person": 0}},
            "BLACK_MARKET_POOL": ["fish"],
            "economy_balance": lambda guild_id, user_id: balances.get((guild_id, user_id), 0),
            "economy_balances": balances,
            "economy_inventory_for": lambda guild_id, user_id: inventory,
            "ADVANCED_FEATURES": {"black_market_purchases": purchases},
            "_af_key": lambda guild_id, user_id: f"{guild_id}:{user_id}",
            "bd_save_data": failed_save,
            "log": NS(exception=lambda *args, **kwargs: None),
            "economy_log": None,
        }
        buy = extract_method(
            ROOT / "cinnamon_modules/advanced_economy.py", "BlackMarketView", "_buy", namespace
        )

        async def unused_log(*args, **kwargs):
            return None
        namespace["economy_log"] = unused_log
        harness = NS(guild_id=1, user_id=7)
        harness._guard = guard.__get__(harness, NS)
        harness._buy = buy.__get__(harness, NS)
        interaction = NS(
            id=123,
            data={"values": ["fish"]},
            user=NS(id=7, __str__=lambda self: "tester"),
            response=NS(send_message=send_message),
        )
        await harness._buy(interaction)

        self.assertEqual(balances[(1, 7)], 500)
        self.assertEqual(inventory, {})
        self.assertEqual(listing["quantity"], 2)
        self.assertEqual(purchases, {})
        self.assertEqual(namespace["ADVANCED_FEATURES"]["black_market_purchase_receipts_v1"]["1"], [])
        self.assertTrue(any("couldn't save" in message.lower() for message in responses))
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
            "ECONOMY_ITEMS": {"plank": {"name": "Plank", "emoji": "🪵", "max_per_person": 0}},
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
