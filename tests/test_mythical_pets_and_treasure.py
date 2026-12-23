"""Regression tests for Mythical pet passives and the unified fishing system."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PETS = ROOT / "cinnamon_modules" / "collectible_pets_crime.py"
FISHING = ROOT / "cinnamon_modules" / "fishing_system.py"
ADVANCED = ROOT / "cinnamon_modules" / "advanced_economy.py"
MAIN = ROOT / "main.py"


class MythicalPetTests(unittest.TestCase):
    def test_mythical_pets_are_in_normal_discovery_catalog(self):
        tree = ast.parse(PETS.read_text(encoding="utf-8"))
        catalog = next(node.value for node in tree.body
                       if isinstance(node, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == "_COLLECTIBLE_PET_CATALOG"
                               for t in node.targets))
        entries = {
            next(v.value for k, v in zip(item.keys, item.values)
                 if isinstance(k, ast.Constant) and k.value == "species"):
            next(v.value for k, v in zip(item.keys, item.values)
                 if isinstance(k, ast.Constant) and k.value == "ability")
            for item in catalog.elts
        }
        expected = {
            "Griffin": "mission_master", "Kitsune": "double_illusion",
            "Kraken": "treasure_hunter", "Golem": "unbreakable_core",
            "Starling": "cosmic_jackpot", "Owl": "night_watch",
        }
        for species, ability in expected.items():
            self.assertEqual(entries.get(species), ability)

    def test_kitsune_golem_and_starling_have_live_integrations(self):
        advanced = ADVANCED.read_text(encoding="utf-8")
        pets = PETS.read_text(encoding="utf-8")
        self.assertIn('"double_illusion"', advanced)
        self.assertIn("Kitsune's Double Illusion", advanced)
        self.assertIn('"unbreakable_core"', advanced)
        self.assertIn("Golem's Unbreakable Core", advanced)
        self.assertIn('"cosmic_jackpot"', pets)
        self.assertIn("return amount * 2", pets)


class FishingIntegrationTests(unittest.TestCase):
    def test_unified_command_is_loaded_and_old_modules_are_retired(self):
        main = MAIN.read_text(encoding="utf-8")
        fishing = FISHING.read_text(encoding="utf-8")
        self.assertIn('"fishing_system.py"', main)
        self.assertIn('@bot.tree.command(name="fish"', fishing)
        self.assertNotIn('"cinnamon_adventure_fishing.py"', main)
        self.assertNotIn('"cinnamon_fishing_game.py"', main)
        self.assertFalse((ROOT / "cinnamon_modules" / "cinnamon_adventure_fishing.py").exists())
        self.assertFalse((ROOT / "cinnamon_modules" / "cinnamon_fishing_game.py").exists())

    def test_fishing_journal_shows_lifetime_records_and_collection_rewards(self):
        fishing = FISHING.read_text(encoding="utf-8")
        for label in ("Lifetime catches", "Biggest catch", "Rarest catch", "Collection badges", "Unlocked titles"):
            self.assertIn(label, fishing)

    def test_treasure_and_kraken_hooks_are_integrated(self):
        fishing = FISHING.read_text(encoding="utf-8")
        self.assertIn('"treasure_chest": 0.25', fishing)
        self.assertIn('"treasure_hunter"', fishing)
        self.assertIn('"Treasure Fishing Rod"', fishing)
        self.assertIn('name="fish"', fishing)

    def test_obsolete_rod_repair_is_not_offered(self):
        advanced = ADVANCED.read_text(encoding="utf-8")
        self.assertNotIn('Choice(name="🔧 Repair Fishing Rod"', advanced)


if __name__ == "__main__":
    unittest.main()
