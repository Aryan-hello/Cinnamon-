"""Consistency checks for the Adventure story and unified Fishing Grounds."""
import ast
from pathlib import Path
import unittest

BASE = Path(__file__).resolve().parents[1]
STORY = BASE / "cinnamon_modules" / "cinnamon_adventure_story.py"
FISHING = BASE / "cinnamon_modules" / "fishing_system.py"
MAIN = BASE / "main.py"
SETUP = BASE / "cinnamon_modules" / "server_setup.py"
DASHBOARD = BASE / "dashboard.py"


class StoryTests(unittest.TestCase):
    def test_all_scenes_have_three_choices_and_solvable_puzzles(self):
        root = ast.parse(STORY.read_text())
        scenes = next(n.value for n in root.body if isinstance(n, ast.Assign) and
                      any(isinstance(t, ast.Name) and t.id == "_WLS_SCENES" for t in n.targets))
        self.assertGreaterEqual(len(scenes.elts), 25)
        for entry in scenes.elts:
            opts = entry.args[4]
            self.assertEqual(len(opts.elts), 3)
            self.assertTrue(any(isinstance(o.elts[-1], ast.Constant) and o.elts[-1].value for o in opts.elts))
        self.assertIn("100_000", STORY.read_text())

    def test_new_fishing_module_loads_before_story_and_old_modules_are_removed(self):
        main = MAIN.read_text()
        self.assertLess(main.index('"fishing_system.py"'), main.index('"cinnamon_adventure_story.py"'))
        self.assertIn('"wildlands_fishing_v1"', FISHING.read_text())
        self.assertNotIn('"cinnamon_adventure_fishing.py"', main)
        self.assertNotIn('"cinnamon_fishing_game.py"', main)
        self.assertFalse((BASE / "cinnamon_modules" / "cinnamon_adventure_fishing.py").exists())
        self.assertFalse((BASE / "cinnamon_modules" / "cinnamon_fishing_game.py").exists())

    def test_story_compatibility_does_not_restore_fishing_regions_or_merchants(self):
        fishing = FISHING.read_text()
        story = STORY.read_text()
        setup = SETUP.read_text()
        dashboard = DASHBOARD.read_text()
        self.assertIn("def _wlf_player", fishing)
        self.assertIn("def _wlf_area", fishing)
        self.assertIn("async def _wlf_award_story_access", fishing)
        self.assertIn("Fishing is now available", fishing)
        self.assertIn("Fishing is available through /fish", story)
        self.assertNotIn("_wlf_refresh_channel", setup)
        self.assertNotIn("_wlf_required_roles", setup)
        self.assertNotIn("merchant_access", dashboard)
        self.assertNotIn("Fishing Merchant", dashboard)

    def test_fishing_data_preserves_legacy_root_and_uses_universal_location(self):
        fishing = FISHING.read_text()
        self.assertIn('advanced_features_data.setdefault("wildlands_fishing_v1", {})', fishing)
        self.assertIn('"the_fishing_grounds"', fishing)
        self.assertIn("fishing_schema", fishing)
        self.assertIn("regional_milestones", fishing)
        self.assertIn("player.pop(\"area\", None)", fishing)
        self.assertIn('server.pop("merchant_windows", None)', fishing)


if __name__ == "__main__":
    unittest.main()
