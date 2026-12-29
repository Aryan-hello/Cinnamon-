"""Focused regressions for durable 20-minute Black Market drops."""
import ast
import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "cinnamon_modules" / "black_market_drops.py"


def load_functions(names, namespace):
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    nodes = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names
    ]
    found = {node.name for node in nodes}
    missing = set(names) - found
    if missing:
        raise AssertionError(f"Missing helpers: {sorted(missing)}")
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(MODULE), "exec"), namespace)
    return namespace


def drop_namespace(root, *, save_result=True, now=1000):
    async def save():
        return save_result

    async def noop(*args, **kwargs):
        return None

    ns = {
        "_BM_DROP_LOCKS": {},
        "_BM_REGISTERED_MESSAGES": set(),
        "_bm_asyncio": asyncio,
        "_bm_copy": copy,
        "_bm_drop_root": lambda: root,
        "_bm_member_cap_reached": None,
        "_bm_drop_is_expired": None,
        "_bm_append_audit": lambda *args, **kwargs: None,
        "_bm_emit_log": noop,
        "bd_save_data": save,
        "economy_log": noop,
        "economy_balances": {(1, 9): 1000},
        "economy_inventory_for": lambda gid, uid: inventories.setdefault((int(gid), int(uid)), {}),
        "economy_balance": lambda gid, uid: balances.get((int(gid), int(uid)), 0),
        "ECONOMY_ITEMS": {
            "rare": {"name": "Rare", "emoji": "💎"},
            "common": {"name": "Common", "emoji": "🐾"},
        },
        "time": SimpleNamespace(time=lambda: now),
        "log": SimpleNamespace(error=lambda *a, **k: None, exception=lambda *a, **k: None),
    }
    balances = ns["economy_balances"]
    inventories = {}
    ns["_test_inventories"] = inventories
    return ns


class BlackMarketDropLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def test_twenty_minute_window_and_daily_scheduler_are_deterministic(self):
        ns = load_functions(
            ["_bm_drop_is_expired", "_bm_daily_spawn_due"],
            {"time": SimpleNamespace(time=lambda: 1000)},
        )
        expired = ns["_bm_drop_is_expired"]
        due = ns["_bm_daily_spawn_due"]
        record = {"status": "active", "expires_at": 2200}
        self.assertFalse(expired(record, now=2199))
        self.assertTrue(expired(record, now=2200))
        self.assertTrue(expired({"status": "expired", "expires_at": 9999}, now=1000))
        self.assertTrue(due(None, "2026-12-29"))
        self.assertFalse(due("2026-12-29", "2026-12-29"))
        self.assertTrue(due("2026-12-28", "2026-12-29"))

    def test_per_member_caps_one_and_ten_reset_only_with_a_new_drop(self):
        ns = load_functions(["_bm_member_cap_reached"], {})
        cap = ns["_bm_member_cap_reached"]
        record = {"purchase_counts": {"9": {"rare": 1, "common": 9}}}
        self.assertTrue(cap(record, 9, "rare", 1))
        self.assertFalse(cap(record, 9, "common", 10))
        record["purchase_counts"]["9"]["common"] = 10
        self.assertTrue(cap(record, 9, "common", 10))
        next_drop = {"drop_id": "new-drop", "purchase_counts": {}}
        self.assertFalse(cap(next_drop, 9, "rare", 1))
        self.assertFalse(cap(next_drop, 9, "common", 10))

    def test_discord_command_maps_to_dedicated_spawn_permission_slot(self):
        path = ROOT / "cinnamon_modules" / "command_access.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(item for item in tree.body if isinstance(item, ast.FunctionDef)
                    and item.name == "cinnamon_command_access_slot")
        namespace = {"_cca_re": __import__("re")}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
        self.assertEqual(namespace["cinnamon_command_access_slot"]("black-market-spawn"), "black_market_spawn")

    def test_manual_spawn_permission_denies_unconfigured_and_unauthorized_members(self):
        ns = load_functions(
            ["_bm_manual_spawn_allowed"],
            {"cinnamon_command_access_decision": lambda member, slot: member.decision},
        )
        allowed = SimpleNamespace(decision=True)
        denied = SimpleNamespace(decision=False)
        unconfigured_non_admin = SimpleNamespace(
            decision=None, guild_permissions=SimpleNamespace(administrator=False),
            id=5, guild=SimpleNamespace(owner_id=1),
        )
        admin = SimpleNamespace(
            decision=None, guild_permissions=SimpleNamespace(administrator=True),
            id=5, guild=SimpleNamespace(owner_id=1),
        )
        self.assertTrue(ns["_bm_manual_spawn_allowed"](allowed))
        self.assertFalse(ns["_bm_manual_spawn_allowed"](denied))
        self.assertFalse(ns["_bm_manual_spawn_allowed"](unconfigured_non_admin))
        self.assertTrue(ns["_bm_manual_spawn_allowed"](admin))

    def test_deleted_configured_channel_falls_back_to_public_general(self):
        class Channel:
            def __init__(self, name):
                self.name = name
            def permissions_for(self, member):
                return SimpleNamespace(send_messages=True, embed_links=True)

        general = Channel("general")
        fallback = SimpleNamespace(
            get_channel=lambda channel_id: None,
            system_channel=None,
            text_channels=[Channel("random"), general],
            me=object(),
        )
        ns = load_functions(["_bm_resolve_channel"], {})
        self.assertIs(ns["_bm_resolve_channel"](fallback, 123), general)
        fallback.text_channels = [Channel("random")]
        self.assertIsNone(ns["_bm_resolve_channel"](fallback, 123))

    async def test_expiry_deletes_message_marks_record_and_blocks_late_open(self):
        deleted = []
        async def delete_message(guild, drop):
            deleted.append(drop["message_id"])
            return True
        async def save():
            return True
        async def emit(*args, **kwargs):
            return None
        audit = []
        audit_root = {}
        ns = load_functions(
            ["_bm_expire_drop", "_bm_drop_is_expired"],
            {
                "_bm_copy": copy,
                "_bm_audit_root": lambda: audit_root,
                "_bm_remove_cleanup": lambda *args: None,
                "_bm_queue_cleanup": lambda *args: None,
                "_bm_delete_message": delete_message,
                "_bm_append_audit": lambda *args: audit.append(args),
                "_bm_emit_log": emit,
                "bd_save_data": save,
                "time": SimpleNamespace(time=lambda: 1200),
                "log": SimpleNamespace(error=lambda *a, **k: None),
            },
        )
        guild = SimpleNamespace(id=1)
        record = {
            "drop_id": "drop-1", "status": "active", "channel_id": 10,
            "message_id": 20, "expires_at": 1200,
        }
        self.assertTrue(await ns["_bm_expire_drop"](guild, record, now=1200))
        self.assertEqual(deleted, [20])
        self.assertEqual(record["status"], "expired")
        self.assertTrue(record["message_deleted"])
        self.assertTrue(record["expiry_saved"])
        self.assertTrue(ns["_bm_drop_is_expired"](record, now=1200))
        self.assertEqual(audit[0][1], "Black Market drop expired")

    async def test_late_slash_open_gets_ephemeral_expired_response(self):
        responses = []
        async def send(interaction, message, ephemeral=False):
            responses.append((message, ephemeral))
        ns = load_functions(
            ["_bm_open_current_drop"],
            {
                "_bm_drop_root": lambda: {"1": {"drop_id": "expired", "status": "expired"}},
                "cinnamon_send": send,
            },
        )
        interaction = SimpleNamespace(guild=SimpleNamespace(id=1))
        await ns["_bm_open_current_drop"](interaction)
        self.assertEqual(responses, [("This Black Market drop has expired.", True)])

    async def test_cleanup_queue_retries_old_expired_drop_after_new_drop_replaces_it(self):
        deleted = []
        current = {"drop_id": "new", "status": "active", "expires_at": 9999,
                   "channel_id": 10, "message_id": 200}
        old = {"drop_id": "old", "status": "expired", "expires_at": 500,
               "channel_id": 10, "message_id": 100, "message_deleted": False}
        root = {"1": current}
        queue = {"1": [old]}
        async def expire(guild, record, **kwargs):
            deleted.append(record["message_id"])
            record["message_deleted"] = True
            queue["1"] = [row for row in queue["1"] if row["drop_id"] != record["drop_id"]]
            return True
        ns = load_functions(
            ["_bm_cleanup_guild_drop", "_bm_retry_cleanup_queue"],
            {
                "_bm_drop_root": lambda: root,
                "_bm_cleanup_root": lambda: queue,
                "_BM_DROP_LOCKS": {},
                "_bm_asyncio": asyncio,
                "_bm_drop_is_expired": lambda record, now=None: record["expires_at"] <= now,
                "_BM_REGISTERED_MESSAGES": {200},
                "_bm_expire_drop": expire,
                "discord": SimpleNamespace(NotFound=Exception, Forbidden=Exception, HTTPException=Exception),
            },
        )
        guild = SimpleNamespace(id=1, get_channel=lambda channel_id: object())
        changed = await ns["_bm_cleanup_guild_drop"](guild, now=1000)
        self.assertTrue(changed)
        self.assertEqual(deleted, [100])
        self.assertEqual(queue["1"], [])

    async def test_startup_cleanup_expires_drop_that_elapsed_during_restart(self):
        deleted = []
        async def expire(guild, record, **kwargs):
            deleted.append(record["message_id"])
            record.update(status="expired", message_deleted=True, expiry_saved=True)
            return True
        root = {"1": {"drop_id": "old", "status": "active", "expires_at": 500,
                      "message_id": 22, "channel_id": 11}}
        ns = load_functions(
            ["_bm_cleanup_guild_drop", "_bm_drop_is_expired"],
            {
                "_bm_drop_root": lambda: root,
                "_BM_DROP_LOCKS": {},
                "_bm_asyncio": asyncio,
                "_bm_drop_is_expired": lambda record, now=None: record["expires_at"] <= now,
                "_bm_expire_drop": expire,
                "_BM_REGISTERED_MESSAGES": set(),
                "time": SimpleNamespace(time=lambda: 1000),
            },
        )
        changed = await ns["_bm_cleanup_guild_drop"](SimpleNamespace(id=1), now=1000)
        self.assertTrue(changed)
        self.assertEqual(deleted, [22])
        self.assertEqual(root["1"]["status"], "expired")

    async def test_drop_purchase_enforces_caps_and_deduplicates_retries(self):
        root = {"1": {
            "drop_id": "drop-2", "status": "active", "expires_at": 9999,
            "items": {
                "rare": {"price": 10, "quantity": 10, "per_member_limit": 1},
                "common": {"price": 5, "quantity": 20, "per_member_limit": 10},
            },
            "purchase_counts": {},
        }}
        ns = drop_namespace(root, save_result=True, now=1000)
        ns["time"] = SimpleNamespace(time=lambda: 1000)
        ns["_bm_drop_is_expired"] = lambda record, now=None: record.get("status") != "active" or record["expires_at"] <= now
        ns["_bm_member_cap_reached"] = load_functions(["_bm_member_cap_reached"], {})["_bm_member_cap_reached"]
        load_functions(["_bm_purchase_drop_item"], ns)
        buy = ns["_bm_purchase_drop_item"]
        ok, _ = await buy(1, "drop-2", 9, "rare", interaction_id="int-1")
        self.assertTrue(ok)
        ok, message = await buy(1, "drop-2", 9, "rare", interaction_id="int-2")
        self.assertFalse(ok)
        self.assertIn("limit", message)
        ok, _ = await buy(1, "drop-2", 9, "common", interaction_id="int-3")
        self.assertTrue(ok)
        ok, message = await buy(1, "drop-2", 9, "common", interaction_id="int-3")
        self.assertFalse(ok)
        self.assertIn("already processed", message)
        for index in range(4, 13):
            ok, _ = await buy(1, "drop-2", 9, "common", interaction_id=f"int-{index}")
            self.assertTrue(ok)
        ok, message = await buy(1, "drop-2", 9, "common", interaction_id="int-13")
        self.assertFalse(ok)
        self.assertIn("limit", message)
        self.assertEqual(root["1"]["purchase_counts"]["9"], {"rare": 1, "common": 10})
        self.assertEqual(root["1"]["processed_interactions"][-1], "int-12")

    async def test_purchase_save_failure_restores_catnip_inventory_stock_and_caps(self):
        root = {"1": {
            "drop_id": "drop-3", "status": "active", "expires_at": 9999,
            "items": {"rare": {"price": 25, "quantity": 2, "per_member_limit": 1}},
            "purchase_counts": {},
        }}
        ns = drop_namespace(root, save_result=False, now=1000)
        ns["time"] = SimpleNamespace(time=lambda: 1000)
        ns["_bm_drop_is_expired"] = lambda record, now=None: record.get("status") != "active" or record["expires_at"] <= now
        ns["_bm_member_cap_reached"] = load_functions(["_bm_member_cap_reached"], {})["_bm_member_cap_reached"]
        load_functions(["_bm_purchase_drop_item"], ns)
        before_balance = ns["economy_balances"][(1, 9)]
        ok, message = await ns["_bm_purchase_drop_item"](1, "drop-3", 9, "rare", interaction_id="retry-1")
        self.assertFalse(ok)
        self.assertIn("restored", message)
        self.assertEqual(ns["economy_balances"][(1, 9)], before_balance)
        self.assertEqual(ns["_test_inventories"][(1, 9)], {})
        self.assertEqual(root["1"]["items"]["rare"]["quantity"], 2)
        self.assertEqual(root["1"].get("purchase_counts", {}), {})
        self.assertEqual(root["1"]["processed_interactions"], [])

    async def test_deleted_message_is_treated_as_cleaned_up_and_429_is_retried(self):
        class NotFound(Exception):
            pass
        class Forbidden(Exception):
            pass
        class HTTPException(Exception):
            def __init__(self, status, retry_after=0):
                self.status = status
                self.retry_after = retry_after
        class Message:
            def __init__(self):
                self.attempts = 0
            async def delete(self):
                self.attempts += 1
                if self.attempts < 3:
                    raise HTTPException(429, 0)
        message = Message()
        channel = SimpleNamespace(fetch_message=lambda message_id: None)
        async def fetch_message(message_id):
            return message
        channel.fetch_message = fetch_message
        sleeps = []
        async def sleep(seconds):
            sleeps.append(seconds)
        ns = load_functions(
            ["_bm_delete_message"],
            {
                "discord": SimpleNamespace(NotFound=NotFound, Forbidden=Forbidden, HTTPException=HTTPException),
                "_bm_asyncio": SimpleNamespace(sleep=sleep),
                "log": SimpleNamespace(warning=lambda *a, **k: None),
            },
        )
        guild = SimpleNamespace(id=1, get_channel=lambda channel_id: channel)
        self.assertTrue(await ns["_bm_delete_message"](guild, {"channel_id": 10, "message_id": 20}))
        self.assertEqual(message.attempts, 3)
        self.assertEqual(len(sleeps), 2)

        async def missing(message_id):
            raise NotFound()
        channel.fetch_message = missing
        self.assertTrue(await ns["_bm_delete_message"](guild, {"channel_id": 10, "message_id": 21}))

    async def test_staff_manual_spawn_persists_twenty_minute_drop_and_actor(self):
        class Embed:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
            def add_field(self, **kwargs):
                return None
            def set_footer(self, **kwargs):
                return None
        class View:
            def __init__(self, *args, **kwargs):
                self.args = args
        class Message:
            id = 555
            async def delete(self):
                self.deleted = True
        message = Message()
        class Channel:
            id = 501
            mention = "<#501>"
            def permissions_for(self, member):
                return SimpleNamespace(send_messages=True, embed_links=True, view_channel=True)
            async def send(self, **kwargs):
                self.payload = kwargs
                return message
        channel = Channel()
        root = {}
        scheduler = {}
        audit_root = {}
        async def save():
            return True
        async def emit(*args, **kwargs):
            return None
        audit = []
        ns = load_functions(
            ["_bm_spawn_drop"],
            {
                "_BM_DROP_LOCKS": {}, "_BM_REGISTERED_MESSAGES": set(),
                "_BM_DROP_SECONDS": 1200,
                "_bm_asyncio": asyncio, "_bm_copy": copy,
                "_bm_config_root": lambda: {"1": {"channel_id": 501}},
                "_bm_drop_root": lambda: root,
                "_bm_scheduler_root": lambda: scheduler,
                "_bm_audit_root": lambda: audit_root,
                "_bm_resolve_channel": lambda guild, channel_id: channel,
                "_bm_make_drop_items": lambda guild_id, drop_id: {
                    "rare": {"price": 10, "quantity": 1, "per_member_limit": 1}
                },
                "_bm_append_audit": lambda *args: audit.append(args),
                "_bm_emit_log": emit,
                "bd_save_data": save,
                "time": SimpleNamespace(time=lambda: 1000),
                "_bm_uuid": SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="drop-manual")),
                "discord": SimpleNamespace(Embed=Embed, Color=lambda value: value),
                "BlackMarketDropView": View,
                "ECONOMY_ITEMS": {"rare": {"name": "Rare", "emoji": "💎"}},
                "bot": SimpleNamespace(add_view=lambda *args, **kwargs: None),
                "log": SimpleNamespace(exception=lambda *a, **k: None),
            },
        )
        guild = SimpleNamespace(id=1, me=object(), default_role=object())
        ok, message_text = await ns["_bm_spawn_drop"](guild, actor_id=77, source="manual")
        self.assertTrue(ok, message_text)
        record = root["1"]
        self.assertEqual(record["drop_id"], "drop-manual")
        self.assertEqual(record["channel_id"], 501)
        self.assertEqual(record["message_id"], 555)
        self.assertEqual(record["spawned_at"], 1000)
        self.assertEqual(record["expires_at"], 2200)
        self.assertEqual(record["spawned_by"], 77)
        self.assertEqual(record["status"], "active")
        self.assertEqual(record["purchase_counts"], {})
        self.assertNotIn("1", scheduler)
        self.assertEqual(audit[0][1], "Black Market drop spawned")

    async def test_manual_spawn_save_failure_removes_posted_message_and_restores_record(self):
        class Embed:
            def __init__(self, **kwargs):
                pass
            def add_field(self, **kwargs):
                return None
            def set_footer(self, **kwargs):
                return None
        class View:
            def __init__(self, *args, **kwargs):
                pass
        class Message:
            id = 556
            def __init__(self):
                self.deleted = False
            async def delete(self):
                self.deleted = True
        message = Message()
        class Channel:
            id = 501
            mention = "<#501>"
            def permissions_for(self, member):
                return SimpleNamespace(send_messages=True, embed_links=True, view_channel=True)
            async def send(self, **kwargs):
                return message
        channel = Channel()
        root = {"1": {"drop_id": "old", "status": "expired", "message_deleted": True}}
        audit_root = {}
        async def save():
            return False
        async def emit(*args, **kwargs):
            return None
        async def delete_posted(guild, record):
            message.deleted = True
            return True
        ns = load_functions(
            ["_bm_spawn_drop"],
            {
                "_BM_DROP_LOCKS": {}, "_BM_REGISTERED_MESSAGES": set(),
                "_BM_DROP_SECONDS": 1200,
                "_bm_asyncio": asyncio, "_bm_copy": copy,
                "_bm_config_root": lambda: {"1": {"channel_id": 501}},
                "_bm_drop_root": lambda: root,
                "_bm_scheduler_root": lambda: {},
                "_bm_audit_root": lambda: audit_root,
                "_bm_record_spawn_failure": emit,
                "_bm_delete_message": delete_posted,
                "_bm_resolve_channel": lambda guild, channel_id: channel,
                "_bm_make_drop_items": lambda guild_id, drop_id: {
                    "rare": {"price": 10, "quantity": 1, "per_member_limit": 1}
                },
                "_bm_append_audit": lambda *args: None,
                "_bm_emit_log": emit,
                "bd_save_data": save,
                "time": SimpleNamespace(time=lambda: 1000),
                "_bm_uuid": SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="drop-failed")),
                "discord": SimpleNamespace(Embed=Embed, Color=lambda value: value),
                "BlackMarketDropView": View,
                "ECONOMY_ITEMS": {"rare": {"name": "Rare", "emoji": "💎"}},
                "bot": SimpleNamespace(add_view=lambda *args, **kwargs: None),
                "log": SimpleNamespace(exception=lambda *a, **k: None),
            },
        )
        guild = SimpleNamespace(id=1, me=object(), default_role=object())
        ok, message_text = await ns["_bm_spawn_drop"](guild, actor_id=77, source="manual")
        self.assertFalse(ok)
        self.assertIn("snapshot", message_text.lower())
        self.assertTrue(message.deleted)
        self.assertEqual(root["1"]["drop_id"], "old")

    def test_dashboard_and_discord_paths_are_wired_to_the_same_drop_service(self):
        source = MODULE.read_text(encoding="utf-8")
        dashboard = (ROOT / "dashboard.py").read_text(encoding="utf-8")
        setup = (ROOT / "cinnamon_modules" / "server_setup.py").read_text(encoding="utf-8")
        access = (ROOT / "cinnamon_modules" / "command_access.py").read_text(encoding="utf-8")
        main = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"black_market_drops.py"', main)
        self.assertIn('name="black-market-spawn"', source)
        self.assertIn('black_market_drop_spawn', dashboard)
        self.assertIn('black_market_drop_config', dashboard)
        self.assertIn('black_market_channel:', setup)
        self.assertIn('"black_market_spawn"', access)
        self.assertIn('black_market_enabled', dashboard)
        self.assertIn('per_member_limit', dashboard)


if __name__ == "__main__":
    unittest.main()
