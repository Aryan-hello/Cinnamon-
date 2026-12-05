"""Regression tests for the Fishing Collection Book."""
from pathlib import Path
import ast
import random
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FISHING = ROOT / "cinnamon_modules" / "cinnamon_adventure_fishing.py"
FISHING_GAME = ROOT / "cinnamon_modules" / "cinnamon_fishing_game.py"


def collection_namespace():
    source = FISHING.read_text(encoding="utf-8")
    tree = ast.parse(source)
    wanted_assignments = {
        "_WLF_AREAS", "_WLF_RARITIES", "_WLF_FISH_NAMES", "_WLF_VALUES",
        "_WLF_WEIGHT_RANGES_KG", "_WLF_COLLECTION_MILESTONES", "_WLF_FISH",
    }
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
            if names & wanted_assignments:
                nodes.append(node)
        elif isinstance(node, ast.For) and any(
            isinstance(child, ast.Assign) and any(
                isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == "_WLF_FISH"
                for target in child.targets
            )
            for child in ast.walk(node)
        ):
            nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in {
            "_wlf_roll_weight", "_wlf_collection_data", "_wlf_record_catch"
        }:
            nodes.append(node)

    players = {}

    def player_for(guild_id, user_id):
        return players.setdefault((guild_id, user_id), {
            "seen": [], "fish": {}, "collection_book": {}
        })

    namespace = {
        "_wlf_random": random,
        "_wlf_time": time,
        "_wlf_player": player_for,
    }
    module = ast.Module(body=nodes, type_ignores=[])
    exec(compile(module, str(FISHING), "exec"), namespace)
    namespace["_test_players"] = players
    return namespace


class FishingCollectionBookTests(unittest.TestCase):
    def test_book_records_first_discovery_weight_and_lifetime_catches(self):
        ns = collection_namespace()
        record = ns["_wlf_record_catch"](1, 2, "whispering_woods:0", 1,
                                         bait="Normal Bait", rod="Woodland Rod")
        player = ns["_test_players"][(1, 2)]
        book = player["collection_book"]
        species = book["species"]["whispering_woods:0"]

        self.assertTrue(record["is_new"])
        self.assertEqual(record["unique_count"], 1)
        self.assertEqual(book["total_catches"], 1)
        self.assertGreaterEqual(species["biggest_kg"], 0.20)
        self.assertLessEqual(species["biggest_kg"], 2.50)
        self.assertIsNotNone(species["first_discovered_at"])
        self.assertEqual(book["biggest_catch"]["bait"], "Normal Bait")

        repeated = ns["_wlf_record_catch"](1, 2, "whispering_woods:0", 2)
        self.assertFalse(repeated["is_new"])
        self.assertEqual(book["total_catches"], 3)
        self.assertEqual(species["catches"], 3)

    def test_regional_completion_unlocks_badge_and_title(self):
        ns = collection_namespace()
        player = ns["_wlf_player"](5, 6)
        result = None
        for rarity_index in range(6):
            result = ns["_wlf_record_catch"](5, 6, f"whispering_woods:{rarity_index}")
        book = player["collection_book"]

        self.assertIn("Whispering Woods Keeper", book["badges"])
        self.assertIn("Whispering Woods Angler", player["collection_titles"])
        self.assertIn("Local Legend", player["collection_titles"])
        self.assertTrue(result["regional_unlocks"])

    def test_legacy_discoveries_keep_unknown_discovery_dates(self):
        ns = collection_namespace()
        player = ns["_wlf_player"](7, 8)
        player["seen"] = ["quiet_shore:0"]
        player["fish"] = {"quiet_shore:0": 2}

        book = ns["_wlf_collection_data"](player)
        legacy = book["species"]["quiet_shore:0"]

        self.assertIsNone(legacy["first_discovered_at"])
        self.assertFalse(legacy["first_discovery_known"])
        self.assertEqual(legacy["catches"], 2)

    def test_live_fishing_game_records_collection_data_on_successful_catch(self):
        game = FISHING_GAME.read_text(encoding="utf-8")
        self.assertIn("_wlf_record_catch(", game)
        self.assertIn("book_result['biggest_weight']", game)
        self.assertIn("book_result['milestone_unlocks']", game)

    def test_book_is_single_entry_point_with_journal_and_title_menus(self):
        source = FISHING.read_text(encoding="utf-8")
        self.assertIn("class _WLFCollectionBookView", source)
        self.assertIn("name='book', description='Open your Fishing Collection Book and its menus'", source)
        self.assertNotIn("@_wlf_group.command(name='journal'", source)
        self.assertNotIn("@_wlf_group.command(name='set-title'", source)
        self.assertIn('value="journal"', source)
        self.assertIn('value="titles"', source)
        self.assertIn('placeholder="Choose a fishing region"', source)
        self.assertIn('placeholder="Choose a title to equip or remove"', source)
        self.assertIn("Regional completion", source)
        self.assertIn("First discovery:", source)


if __name__ == "__main__":
    unittest.main()
