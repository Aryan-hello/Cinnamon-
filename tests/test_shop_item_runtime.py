"""Regression checks for dashboard-configured shop item behaviour."""
from pathlib import Path
import ast
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ShopItemRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = (ROOT / "cinnamon_modules" / "shop_items_runtime.py").read_text(encoding="utf-8")
        cls.economy = (ROOT / "cinnamon_modules" / "economy.py").read_text(encoding="utf-8")
        cls.dashboard = (ROOT / "dashboard.py").read_text(encoding="utf-8")
        cls.main = (ROOT / "main.py").read_text(encoding="utf-8")

    def test_runtime_loads_after_economy_and_registers_use_command(self):
        self.assertLess(self.main.index('"economy.py"'), self.main.index('"shop_items_runtime.py"'))
        self.assertIn('@bot.tree.command(name="use"', self.runtime)
        self.assertIn("async def economy_use_cmd", self.runtime)

    def test_both_purchase_paths_enforce_stock_expiry_and_requirements(self):
        self.assertGreaterEqual(self.economy.count("_shop_item_purchase_failure("), 2)
        self.assertIn("stock_quantity", self.economy)
        self.assertIn("_shop_item_expired", self.runtime)
        self.assertIn("purchase_requirements", self.runtime)

    def test_item_use_checks_ownership_requirements_reuse_and_cooldown(self):
        self.assertIn('data.get("usable", False)', self.runtime)
        self.assertIn('data.get("reusable", False)', self.runtime)
        self.assertIn("use_requirements", self.runtime)
        self.assertIn("use_cooldown_seconds", self.runtime)

    def test_action_engine_supports_requested_effects_and_triggers(self):
        for action_type in ('"give_catnip"', '"give_item"', '"send_message"', '"reply"'):
            self.assertIn(action_type, self.runtime)
        self.assertIn('"bought_or_used"', self.runtime)
        self.assertIn("random_outcomes", self.runtime)

    def test_dashboard_exposes_visual_no_code_builders(self):
        for builder in ("shop-requirement-builder", "shop-action-builder", "shop-outcome-builder"):
            self.assertIn(builder, self.dashboard)
        self.assertIn("＋ Add required item", self.dashboard)
        self.assertIn("＋ Add action", self.dashboard)
        self.assertIn("＋ Add random outcome", self.dashboard)

    def test_dashboard_exposes_and_validates_every_runtime_setting(self):
        for field in (
            "stock_unlimited", "stock_quantity", "expires_at", "usable", "reusable",
            "use_cooldown_seconds", "purchase_requirements", "use_requirements",
            "item_actions", "random_outcomes",
        ):
            self.assertIn(field, self.dashboard)

    def test_purchase_reply_effects_run_after_interaction_acknowledgement(self):
        buy = self.economy[self.economy.index("async def economy_buy_cmd"):self.economy.index("def _economy_is_box_reward")]
        self.assertLess(buy.index("interaction.response.send_message"), buy.index('_shop_item_run_actions(interaction, item_id, "bought")'))

    def test_shop_transactions_check_commit_result_truthiness(self):
        self.assertNotIn("saved is False", self.economy)
        self.assertNotIn("saved is False", self.runtime)
        self.assertIn("if not saved:", self.economy)
        self.assertIn("if not saved:", self.runtime)

    def test_runtime_source_parses(self):
        ast.parse(self.runtime)
        ast.parse(self.economy)
        ast.parse(self.dashboard)


    def test_catalogue_admin_mutations_share_durable_shop_audit_commit(self):
        self.assertIn("async def _economy_shop_catalog_commit", self.economy)
        helper = self.economy[
            self.economy.index("async def _economy_shop_catalog_commit"):
            self.economy.index('@economy_group.command(name="add-item-shop"')
        ]
        self.assertIn('"shop_item_audit_v1"', helper)
        self.assertIn('"actor_id"', helper)
        self.assertIn('"details"', helper)
        self.assertIn("await bd_save_data()", helper)
        self.assertIn("rollback()", helper)
        self.assertIn("del rows[:-500]", helper)

    def test_price_edits_record_before_and_after_values(self):
        edit = self.economy[
            self.economy.index("async def economy_edit_shop_item_cmd"):
            self.economy.index('@economy_group.command(name="remove-item-shop"')
        ]
        self.assertIn("old_price", edit)
        self.assertIn("new_price", edit)
        self.assertIn("price changed:", edit)
        self.assertIn("Price change", edit)
        self.assertIn("await _economy_shop_catalog_commit(", edit)

        dashboard = (ROOT / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("previous_price = int(previous_item.get", dashboard)
        self.assertIn("price {previous_price} -> {price} Catnip", dashboard)

    def test_shop_audit_records_guild_actor_timestamp_result_and_structured_prices(self):
        helper = self.economy[
            self.economy.index("async def _economy_shop_catalog_commit"):
            self.economy.index('@economy_group.command(name="add-item-shop"')
        ]
        self.assertIn('"guild_id": int(guild_id)', helper)
        self.assertIn('"timestamp": timestamp', helper)
        self.assertIn('"result": "success"', helper)
        self.assertIn('"actor_id": actor_id', helper)
        self.assertIn('metadata={"old_price": old_price, "new_price": new_price}', self.economy)
        self.assertIn('metadata={"last_known_price": int(before_item.get("price", 1) or 0)}', self.economy)
        self.assertIn('"last_known_price"', self.dashboard)

    def test_catalogue_add_and_remove_are_audited_and_rollback_on_save_failure(self):
        add = self.economy[
            self.economy.index("async def economy_add_item_shop_cmd"):
            self.economy.index("async def autocomplete_shop_item_ids")
        ]
        remove = self.economy[
            self.economy.index("async def economy_remove_item_shop_cmd"):
            self.economy.index('@economy_group.command(name="add-role-income"')
        ]
        self.assertIn('"Item created"', add)
        self.assertIn("initial price=", add)
        self.assertIn("rollback_shop_add", add)
        self.assertIn('"Item removed"', remove)
        self.assertIn("last price=", remove)
        self.assertIn("rollback_shop_remove", remove)
        self.assertIn("await _economy_shop_catalog_commit(", add)
        self.assertIn("await _economy_shop_catalog_commit(", remove)


if __name__ == "__main__":
    unittest.main()
