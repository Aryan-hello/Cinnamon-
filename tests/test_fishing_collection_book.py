"""Regression tests for the unified Fishing Grounds system."""
import ast
import copy
import random
import time
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FISHING = ROOT / "cinnamon_modules" / "fishing_system.py"


def load_fishing_core():
    tree = ast.parse(FISHING.read_text(encoding="utf-8"))
    wanted_functions = {
        "_fish_slug", "_fish_legacy_key_map", "_fish_migrate_player",
        "_fish_eligible", "_fish_roll_target", "_fish_roll_reward_category",
        "_fish_apply_action", "_fish_action_is_current", "_fish_record_catch",
    }
    wanted_assignments = {
        "_FISH_RARITIES", "_FISH_RARITY_WEIGHTS", "_FISH_WEIGHT_RANGES",
        "_FISH_SELL_VALUES", "_FISH_NAMES_BY_RARITY", "_FISH_CATALOG",
        "_FISH_BAITS", "_FISH_BAIT_BY_NAME", "_FISH_RODS",
        "_FISH_REWARD_WEIGHTS", "_FISH_CHEST_TIERS",
        "_FISH_CHEST_COLLECTIBLES", "_FISH_BEHAVIOURS", "_FISH_LEGACY_AREAS",
        "_FISH_LEGACY_AREA_LABELS", "_FISH_LEGACY_KEYS",
    }
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted_functions:
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in wanted_assignments
            for target in node.targets
        ):
            nodes.append(node)
        elif isinstance(node, ast.For):
            nodes.append(node)
    namespace = {"_fish_random": random, "_fish_time": time, "_fish_copy": copy}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(FISHING), "exec"), namespace)
    return namespace


class FishingSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load_fishing_core()

    def test_catalog_has_exactly_36_fish_and_six_per_rarity(self):
        catalog = self.ns["_FISH_CATALOG"]
        self.assertEqual(len(catalog), 36)
        for rarity in self.ns["_FISH_RARITIES"]:
            self.assertEqual(sum(f["rarity"] == rarity for f in catalog.values()), 6)

    def test_approved_sale_prices_and_weight_ranges(self):
        ns = self.ns
        for rarity, price in {
            "Common": 100, "Uncommon": 250, "Rare": 600,
            "Epic": 1500, "Legendary": 5000, "Mythical": 15000,
        }.items():
            self.assertEqual(ns["_FISH_SELL_VALUES"][rarity], price)
            low, high = ns["_FISH_WEIGHT_RANGES"][rarity]
            self.assertLess(low, high)

    def test_six_bait_mappings_cover_all_fish_and_respect_exclusivity(self):
        baits = self.ns["_FISH_BAITS"]
        self.assertEqual(len(baits), 6)
        owners = {}
        for bait_id, bait in baits.items():
            self.assertGreaterEqual(len(bait["fish"]), 5)
            for name in bait["fish"]:
                owners.setdefault(name, []).append(bait_id)
        self.assertEqual(set(owners), {fish["name"] for fish in self.ns["_FISH_CATALOG"].values()})
        self.assertTrue(all(len(ids) <= 2 for ids in owners.values()))
        for bait_id, bait in baits.items():
            exclusive = sum(owners[name] == [bait_id] for name in bait["fish"])
            self.assertGreaterEqual(exclusive, 3, bait_id)

    def test_fish_selection_never_ignores_bait_eligibility(self):
        ns = self.ns
        rng = random.Random(41)
        original = ns["_fish_random"]
        ns["_fish_random"] = rng
        try:
            for bait_id, bait in ns["_FISH_BAITS"].items():
                for _ in range(40):
                    fish_key = ns["_fish_roll_target"](bait_id)
                    self.assertIn(ns["_FISH_CATALOG"][fish_key]["name"], bait["fish"])
        finally:
            ns["_fish_random"] = original

    def test_reward_categories_are_separate_and_configurable(self):
        weights = self.ns["_FISH_REWARD_WEIGHTS"]
        self.assertEqual(set(weights), {"fish", "sea_grass", "treasure_chest"})
        self.assertAlmostEqual(sum(weights.values()), 100.0)
        self.assertLess(weights["treasure_chest"], weights["sea_grass"])
        self.assertEqual(self.ns["_FISH_RARITY_WEIGHTS"][-1], 0.5)

    def test_stale_or_duplicate_fight_turns_are_rejected(self):
        check = self.ns["_fish_action_is_current"]
        session = {"phase": "fight", "turn": 3}
        self.assertTrue(check(session, 3))
        self.assertFalse(check(session, 2))
        self.assertFalse(check({"phase": "bite", "turn": 3}, 3))

    def test_reaction_actions_change_stamina_and_tension(self):
        ns = self.ns
        session = {"behaviour": "getting tired", "stamina": 100,
                   "max_stamina": 100, "tension": 45, "turn": 0}
        correct = ns["_fish_apply_action"](session, "reel")
        self.assertTrue(correct)
        self.assertEqual(session["stamina"], 80)
        self.assertEqual(session["tension"], 55)
        wrong = {"behaviour": "getting tired", "stamina": 80,
                 "max_stamina": 100, "tension": 45, "turn": 0}
        self.assertFalse(ns["_fish_apply_action"](wrong, "ease"))
        self.assertEqual(wrong["tension"], 65)

    def test_legacy_region_keys_migrate_without_losing_inventory(self):
        player = {
            "fish": {"whispering_woods:0": 3, "quiet_shore:4": 2},
            "seen": ["whispering_woods:0", "quiet_shore:4"],
            "rod": "silver", "rods": ["twig", "silver", "starlit"],
            "bait": {"normal": 7, "glow": 2},
            "treasure_chests": {"common": 2},
            "treasure_items": {"Old Coin": 1},
            "collection_book": {
                "species": {"whispering_woods:0": {"catches": 4, "biggest_kg": 1.2}},
                "regional_milestones": ["region_whispering_woods"],
                "badges": ["First Cast"],
            },
        }
        self.ns["_fish_migrate_player"](player)
        self.assertEqual(player["fish"]["moss_minnow"], 3)
        self.assertEqual(player["fish"]["crown_tuna"], 2)
        self.assertEqual(player["rod"], "silverstream")
        self.assertIn("woodland", player["rods"])
        self.assertEqual(player["bait"]["normal"], 7)
        self.assertEqual(player["treasure_chests"]["common"], 2)
        self.assertEqual(player["treasure_items"]["Old Coin"], 1)
        self.assertIn("moss_minnow", player["collection_book"]["species"])
        self.assertEqual(player["collection_book"]["species"]["moss_minnow"]["catches"], 4)
        self.assertEqual(player["collection_book"]["species"]["crown_tuna"]["catches"], 2)
        self.assertEqual(player["collection_book"]["total_catches"], 6)
        self.assertNotIn("regional_milestones", player["collection_book"])
        self.assertEqual(player["location"], "the_fishing_grounds")

    def test_catch_records_weight_and_collection_progress(self):
        ns = self.ns
        original = ns["_fish_random"]
        ns["_fish_random"] = random.Random(3)
        try:
            player = {"fish": {}, "seen": [], "collection_book": {}, "fishing_stats": {}}
            result = ns["_fish_record_catch"](player, "moss_minnow", bait="normal", rod="woodland")
            self.assertTrue(result["new"])
            self.assertGreaterEqual(result["weight"], 0.20)
            self.assertLessEqual(result["weight"], 2.50)
            self.assertEqual(player["fish"]["moss_minnow"], 1)
            self.assertEqual(player["collection_book"]["species"]["moss_minnow"]["catches"], 1)
        finally:
            ns["_fish_random"] = original


if __name__ == "__main__":
    unittest.main()
