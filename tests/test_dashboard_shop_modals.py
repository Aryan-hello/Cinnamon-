"""Regression checks for modal-first Shop & Items dashboard cards."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ShopWorkshopModalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "dashboard.py").read_text(encoding="utf-8")

    def test_shop_item_cards_have_matching_edit_dialogs(self):
        self.assertIn("data-shop-open='shop-edit-", self.source)
        self.assertIn("<dialog class='shop-item-dialog' id='shop-edit-", self.source)
        self.assertIn("data-shop-open='shop-create-dialog'", self.source)
        self.assertIn("id='shop-create-dialog'", self.source)

    def test_recipe_creation_is_a_card_and_modal(self):
        self.assertIn("data-shop-open='shop-recipe-create-dialog'", self.source)
        self.assertIn("id='shop-recipe-create-dialog'", self.source)
        self.assertIn("NEW CRAFTING RECIPE", self.source)

    def test_recipe_edit_cards_have_dialogs(self):
        self.assertIn("data-shop-open='"+'" + _esc(recipe_dialog_id) + "'+"'", self.source)
        self.assertIn("recipe_dialogs.append", self.source)
        self.assertIn("RECIPE EDITOR", self.source)

    def test_mystery_boxes_are_cards_with_reward_editors(self):
        self.assertIn("shop-box-edit-", self.source)
        self.assertIn("shop-box-card", self.source)
        self.assertIn("MYSTERY BOX EDITOR", self.source)
        self.assertIn('".join(box_dialogs)', self.source)

    def test_modal_open_and_close_handler_is_present(self):
        self.assertIn("document.addEventListener('click'", self.source)
        self.assertIn("data-shop-open", self.source)
        self.assertIn("data-shop-close", self.source)
        self.assertIn("d.showModal()", self.source)


if __name__ == "__main__":
    unittest.main()
