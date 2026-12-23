"""Offline contracts for opt-in Cinnamon jokes and authorized chat moderation."""
import ast
import re
import types
import unittest
from pathlib import Path
from cinnamon_modules.brain_actions import ActionValidationError, parse_action

ROOT=Path(__file__).resolve().parents[1]
ACTIONS=(ROOT/"cinnamon_modules"/"cinnamon_actions.py").read_text(encoding="utf8")
TREE=ast.parse(ACTIONS)


def load_rules():
    functions={"_ca_permission_reason", "_ca_action_impact", "_ca_action_label", "_ca_format_duration", "_ca_recent_records", "_ca_latest_member_action", "_ca_undo_reason"}
    body=[]
    for node in TREE.body:
        if isinstance(node,ast.FunctionDef) and node.name in functions:
            body.append(node)
    ns={"_ca_re":re}
    exec(compile(ast.Module(body=body,type_ignores=[]),"cinnamon_actions.py","exec"),ns)
    return ns


def build_member(guild,uid,rank,admin=False,moderator=False,bot=False):
    return types.SimpleNamespace(
        id=uid,guild=guild,bot=bot,top_role=rank,
        guild_permissions=types.SimpleNamespace(administrator=admin,moderate_members=moderator))


class SafeCinnamonActionsTests(unittest.TestCase):
    def test_exact_staff_instructions_only(self):
        user_id="123456789012345678"
        def parse(text, **kwargs):
            return parse_action(text, requester_id=1, target_ids=[int(user_id)], **kwargs)
        self.assertEqual(parse(f"hey Cinnamon, mute <@{user_id}> for 1 hour").seconds, 3600)
        self.assertEqual(parse(f"Cinnamon: time out <@!{user_id}> 10 seconds").seconds, 10)
        self.assertEqual(parse_action("mute this member for 1 hour", requester_id=1,
                                      target_ids=[], reply_target_id=int(user_id)).seconds, 3600)
        self.assertEqual(parse(f"unmute <@{user_id}>").action, 'moderation.remove_timeout')
        self.assertEqual(parse(f"ban <@{user_id}>").action, 'moderation.ban')
        self.assertEqual(parse(f"kick <@{user_id}>").action, 'moderation.kick')
        for text in (f"mute <@{user_id}> for 1 hour and ban someone",
                     "kick everyone", "mute this member", f"mute {user_id} for 1 hour"):
            with self.subTest(text=text), self.assertRaises(ActionValidationError):
                parse(text)

    def test_time_units_and_limits(self):
        target=123456789012345678
        for quantity, unit, expected in ((1,'sec',1),(10,'seconds',10),(60,'minutes',3600),
                                         (1,'hour',3600),(1,'day',86400)):
            self.assertEqual(parse_action(f'mute <@{target}> for {quantity} {unit}',
                                          requester_id=1,target_ids=[target]).seconds,expected)
        for duration in ('0 seconds','29 days','25 hours'):
            with self.assertRaises(ActionValidationError):
                parse_action(f'mute <@{target}> for {duration}',requester_id=1,target_ids=[target])

    def test_permission_levels_and_role_hierarchy(self):
        fn=load_rules()["_ca_permission_reason"]
        guild=types.SimpleNamespace(id=30,owner_id=9000)
        me=build_member(guild,999,100,bot=True)
        me.guild_permissions=types.SimpleNamespace(moderate_members=True,kick_members=True,ban_members=True)
        guild.me=me
        mod=build_member(guild,111,70,moderator=True)
        ordinary=build_member(guild,222,15)
        self.assertIsNone(fn(guild,mod,ordinary,"timeout"))
        self.assertIsNotNone(fn(guild,mod,ordinary,"ban"))
        admin=build_member(guild,333,80,admin=True)
        self.assertIsNotNone(fn(guild,admin,ordinary,"kick"))
        self.assertIsNotNone(fn(guild,admin,build_member(guild,444,90),"timeout"))
        self.assertIsNotNone(fn(guild,admin,build_member(guild,555,20,moderator=True),"timeout"))
        self.assertIsNotNone(fn(guild,admin,build_member(guild,556,20,admin=True),"kick"))
        self.assertIsNotNone(fn(guild,admin,admin,"kick"))
        self.assertIsNotNone(fn(guild,admin,build_member(guild,9000,10),"kick"))
        self.assertIsNotNone(fn(guild,mod,ordinary,"kick"))
        self.assertIsNone(fn(guild,admin,admin,"actions.history"))
        self.assertIsNotNone(fn(guild,ordinary,ordinary,"actions.history"))
        role_manager = build_member(guild,557,70)
        role_manager.guild_permissions.manage_roles = True
        self.assertIsNone(fn(guild,role_manager,role_manager,"actions.undo_last"))

    def test_role_assignment_checks_member_hierarchy_and_manage_roles(self):
        fn=load_rules()["_ca_permission_reason"]
        guild=types.SimpleNamespace(id=30,owner_id=9000)
        me=build_member(guild,999,100,bot=True)
        me.guild_permissions=types.SimpleNamespace(manage_roles=True)
        guild.me=me
        mod=build_member(guild,111,70,moderator=True)
        mod.guild_permissions.manage_roles=True
        ordinary=build_member(guild,222,15)
        self.assertIsNone(fn(guild,mod,ordinary,"roles.add"))
        self.assertIsNotNone(fn(guild,mod,build_member(guild,333,90),"roles.add"))
        self.assertIsNotNone(fn(guild,mod,build_member(guild,9000,1),"roles.add"))
        no_permission=build_member(guild,444,70,moderator=True)
        self.assertIsNotNone(fn(guild,no_permission,ordinary,"roles.add"))

    def test_opt_in_and_daily_limit(self):
        self.assertIn('server.get("play_enabled", False)',ACTIONS)
        self.assertIn('rec.get("consent", False)',ACTIONS)
        self.assertIn('rec.get("last_play_day") == utcnow.date().isoformat()',ACTIONS)
        self.assertIn('rec["last_play_day"] = utcnow.date().isoformat()',ACTIONS)
        self.assertIn("_ca_random.randint(1, 10)",ACTIONS)
        self.assertIn("member.guild_permissions.administrator",ACTIONS)
        self.assertIn("member.guild_permissions.moderate_members",ACTIONS)
        self.assertIn("member.top_role >= me.top_role",ACTIONS)
        self.assertIn('reason="Cinnamon consensual mini-prank',ACTIONS)
        self.assertIn('@app_commands.checks.has_permissions(administrator=True)',ACTIONS)

    def test_moderation_requires_actor_confirmation_twice(self):
        self.assertIn("interaction.user.id != self.requester_id",ACTIONS)
        self.assertIn("_ca_permission_reason(guild, actor, target, self.action, me=me)",ACTIONS)
        self.assertIn("async with self.lock:",ACTIONS)
        self.assertIn("self.used = True",ACTIONS)
        self.assertIn("await interaction.response.defer(ephemeral=True)",ACTIONS)
        self.assertIn("await send_log(self.gid, title=",ACTIONS)
        self.assertIn("allowed_mentions=discord.AllowedMentions.none()",ACTIONS)
        self.assertIn("not ref.author.bot and ref.guild and ref.guild.id == message.guild.id",ACTIONS)

    def test_action_previews_explain_the_consequences(self):
        rules = load_rules()
        impact = rules["_ca_action_impact"]
        label = rules["_ca_action_label"]
        format_duration = rules["_ca_format_duration"]
        self.assertEqual(format_duration(3661), "1 hour 1 minute 1 second")
        self.assertEqual(format_duration(86400), "1 day")
        self.assertIn("2,000 Catnip", impact("economy.add_catnip", amount=2000))
        self.assertIn("1,500 Catnip", impact("economy.remove_catnip", amount=1500))
        self.assertIn("1 minute", impact("moderation.timeout", seconds=60))
        self.assertIn("Yapper", impact("roles.add", role_name="Yapper"))
        self.assertIn("Bans the member", impact("moderation.ban"))
        self.assertIn("Add 2,000 Catnip", label("economy.add_catnip", amount=2000))

    def test_high_impact_confirmation_requires_a_second_click(self):
        self.assertIn("self.strong_confirmation = requires_strong_confirmation", ACTIONS)
        self.assertGreaterEqual(ACTIONS.count('button.label = "Confirm again"'), 2)
        self.assertIn("No action has been taken yet.", ACTIONS)
        self.assertIn("No actions have been taken yet.", ACTIONS)
        self.assertIn("original 60-second window", ACTIONS)
        self.assertIn("async with self.lock:", ACTIONS)
        self.assertIn("Batch confirmation expired. No actions were taken.", ACTIONS)

    def test_action_plans_require_review_and_show_ordered_exact_targets(self):
        self.assertIn("proposal.is_plan", ACTIONS)
        self.assertIn('Review action plan', ACTIONS)
        self.assertIn('Step {index}.', ACTIONS)
        self.assertIn('Execution order: Steps run in the order shown', ACTIONS)
        self.assertIn('Completed steps are not', ACTIONS)
        self.assertIn('if batch_risk == "low" and not proposal.is_plan:', ACTIONS)

    def test_confirmed_action_plans_execute_kick_and_ban_as_the_requested_actions(self):
        start = ACTIONS.index("class _CABatchConfirm")
        end = ACTIONS.index("class _CAUndoBatchConfirm", start)
        batch_view = ACTIONS[start:end]
        self.assertIn('elif item.action == "moderation.kick":', batch_view)
        self.assertIn('await target.kick(reason=reason)', batch_view)
        self.assertIn('elif item.action == "moderation.ban":', batch_view)
        self.assertIn('await target.ban(reason=reason)', batch_view)
        self.assertIn('if outcome != "committed":', batch_view)

    def test_confirmation_previews_show_risk_scope_and_expiry(self):
        for expected in (
            'name="Impact"', 'name="Risk level"', 'name="Approval window"',
            'name="Affected members"', 'name="Total Catnip"',
            'name="Extra safeguard"', "batch_risk = action_risk_level",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, ACTIONS)

    def test_action_history_is_recent_sorted_and_requester_scoped_for_undo(self):
        rules = load_rules()
        records = {
            "old": {"requester_id": 1, "action": "economy.add_catnip", "outcome": "committed", "at": 1, "actual": 20},
            "newer_other": {"requester_id": 2, "action": "moderation.ban", "outcome": "committed", "at": 3},
            "newer_self": {"requester_id": 1, "action": "moderation.kick", "outcome": "committed", "at": 2},
        }
        recent = rules["_ca_recent_records"](records, limit=2)
        self.assertEqual([item[0] for item in recent], ["newer_other", "newer_self"])
        latest_id, latest = rules["_ca_latest_member_action"](records, 1)
        self.assertEqual(latest_id, "newer_self")
        self.assertEqual(latest["action"], "moderation.kick")

    def test_undo_eligibility_is_limited_to_safe_reversible_receipts(self):
        reason = load_rules()["_ca_undo_reason"]
        self.assertIsNone(reason({"outcome": "committed", "action": "economy.add_catnip", "actual": 500}))
        self.assertIsNone(reason({"outcome": "committed", "action": "roles.add", "target_role_id": 55}))
        self.assertIsNone(reason({"outcome": "committed", "action": "moderation.timeout", "timeout_until": "2026-12-22T18:00:00+00:00"}))
        self.assertIn("cannot be safely", reason({"outcome": "committed", "action": "moderation.ban"}))
        self.assertIn("predates", reason({"outcome": "committed", "action": "moderation.timeout"}))
        self.assertIn("already been undone", reason({"outcome": "committed", "action": "roles.add", "target_role_id": 55, "undone_at": 123}))

    def test_undo_runtime_rechecks_authority_and_records_original_and_reversal(self):
        self.assertIn("async def _ca_perform_undo", ACTIONS)
        self.assertIn("_ca_permission_reason(guild, actor, target, action, me=me)", ACTIONS)
        self.assertIn("original[\"undone_at\"]", ACTIONS)
        self.assertIn("undo_of", ACTIONS)
        self.assertIn("target.remove_roles(", ACTIONS)
        self.assertIn("target.timed_out_until", ACTIONS)
        self.assertIn("do not retry blindly", ACTIONS)

    def test_global_integration_and_admin_dashboard(self):
        main=(ROOT/"main.py").read_text(encoding="utf8")
        core=(ROOT/"cinnamon_modules"/"core_events.py").read_text(encoding="utf8")
        dash=(ROOT/"dashboard.py").read_text(encoding="utf8")
        self.assertLess(main.index('"cinnamon_personality.py"'),main.index('"cinnamon_actions.py"'))
        self.assertIn('_ca_maybe_handle',core)
        self.assertIn("_ca_maybe_handle(message, clean_content)",core)
        self.assertIn("_cinnamon_try_assistance(message, clean_content)",core)
        self.assertIn("await _ca_maybe_prank(message)",core)
        self.assertIn("authorize_dashboard_edit",dash)
        self.assertIn('"play_enabled" in request.form',dash)
        self.assertIn("cinnamon_actions",dash)


class DailyPrankSimulation(unittest.IsolatedAsyncioTestCase):
    async def test_single_consent_based_event_per_utc_day(self):
        import asyncio
        import datetime
        from types import SimpleNamespace

        class Member:
            def __init__(self, guild, uid, staff=False):
                self.guild = guild
                self.id = uid
                self.bot = False
                self.top_role = 10
                self.timed_out_until = None
                self.guild_permissions = SimpleNamespace(administrator=False, moderate_members=staff)
                self.calls = 0

            async def timeout(self, duration, reason):
                self.calls += 1
                self.duration = duration

        class Channel:
            def __init__(self):
                self.messages = []
            async def reply(self, *args, **kwargs):
                self.messages.append((args, kwargs))

        guild = SimpleNamespace(id=50,owner_id=999)
        guild.me = SimpleNamespace(id=51,top_role=100,
                                   guild_permissions=SimpleNamespace(moderate_members=True))
        visitor = Member(guild, 77)
        source=Channel()
        source.guild = guild
        source.author = visitor

        stored = {}
        logs = []
        async def save():
            pass
        async def log(gid, **kwargs):
            logs.append((gid, kwargs))
        relevant={"_ca_server","_ca_user","_ca_maybe_prank"}
        body=[n for n in TREE.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
              and n.name in relevant]
        ns={
            "advanced_features_data":stored,
            "_ca_asyncio":asyncio,
            "_ca_datetime":datetime,
            "_ca_random":SimpleNamespace(random=lambda:0, randint=lambda a,b:5),
            "_CA_LOCKS":{},
            "bd_save_data":save,
            "send_log":log,
            "discord":SimpleNamespace(Member=Member,Forbidden=Exception,HTTPException=Exception,
                AllowedMentions=SimpleNamespace(none=lambda:None)),
        }
        exec(compile(ast.Module(body=body,type_ignores=[]),"cinnamon_actions.py","exec"),ns)
        record=ns["_ca_user"](guild.id,visitor.id)
        record["consent"]=True
        ns["_ca_server"](guild.id)["play_enabled"]=True
        self.assertTrue(await ns["_ca_maybe_prank"](source))
        self.assertEqual(visitor.calls,1)
        self.assertEqual(visitor.duration.total_seconds(),5)
        self.assertFalse(await ns["_ca_maybe_prank"](source))
        self.assertEqual(visitor.calls,1)
        self.assertEqual(len(logs),1)
        record["consent"]=False
        record["last_play_day"]="1900-01-01"
        self.assertFalse(await ns["_ca_maybe_prank"](source))
        self.assertEqual(visitor.calls,1)


if __name__=="__main__":
    unittest.main()
