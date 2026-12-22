"""Offline tests for conversational Hangry Games controls and scheduling."""
import ast
import asyncio
import datetime
import time
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]


class FakeTask:
    def __init__(self):
        self.cancelled = False
        self.finished = False
    def done(self):
        return self.finished
    def cancel(self):
        self.cancelled = True
    def __await__(self):
        async def wait():
            return None
        return wait().__await__()


class AsyncioShim:
    CancelledError = asyncio.CancelledError
    sleep = staticmethod(asyncio.sleep)
    current_task = staticmethod(asyncio.current_task)
    created = []

    @staticmethod
    def create_task(coro):
        coro.close()
        task = FakeTask()
        AsyncioShim.created.append(task)
        return task


class FakeMember:
    def __init__(self, uid, *, bot=False, admin=True):
        self.id = uid
        self.bot = bot
        self.display_name = f"member-{uid}"
        self.mention = f"<@{uid}>"
        self.guild_permissions = SimpleNamespace(
            administrator=admin, manage_messages=admin, moderate_members=admin)
    def __str__(self):
        return self.display_name


class FakeRole:
    def __init__(self, guild, rid, members, name="VIP"):
        self.guild = guild
        self.id = rid
        self.members = members
        self.name = name
        self.managed = False
    def is_default(self):
        return False


class FakeChannel:
    def __init__(self, cid=20):
        self.id = cid
        self.mention = f"<#{cid}>"
        self.sent = []
    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return SimpleNamespace(id=100 + len(self.sent), channel=self)


class FakeGuild:
    def __init__(self, members, role, channel):
        self.id = 10
        self.members = {member.id: member for member in members}
        self.role = role
        self.channel = channel
    def get_role(self, rid):
        return self.role if self.role and self.role.id == rid else None
    def get_member(self, uid):
        return self.members.get(uid)
    async def fetch_member(self, uid):
        return self.members[uid]


class FakeBot:
    def __init__(self, guild, channel):
        self.guild = guild
        self.channel = channel
    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None
    def get_channel(self, cid):
        return self.channel if cid == self.channel.id else None
    async def fetch_channel(self, cid):
        return self.channel


class FakeMessage:
    def __init__(self, guild, channel, author, mid=30):
        self.guild, self.channel, self.author, self.id = guild, channel, author, mid


class FakeDiscord:
    Message = FakeMessage
    Role = FakeRole
    HTTPException = type("HTTPException", (Exception,), {})
    NotFound = type("NotFound", (HTTPException,), {})
    Forbidden = type("Forbidden", (HTTPException,), {})
    AllowedMentions = SimpleNamespace(none=lambda: None)
    Color = SimpleNamespace(red=lambda: "red")


def load_hangry_controls():
    source = (ROOT / "cinnamon_modules" / "hangry_games.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    cog = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == "HangryGamesCog")
    keep = {
        "_busy", "preview_role_game_from_chat", "schedule_role_game_from_chat",
        "_run_scheduled_game", "cancel_from_chat", "set_lobby_prize_from_chat", "on_ready", "_restore_scheduled_games",
        "_reserve_scheduled_budget", "_refund_scheduled_budget",
    }
    methods = [node for node in cog.body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
               and node.name in keep]
    for method in methods:
        method.decorator_list = []
    fake_class = ast.ClassDef(name="HangryControls", bases=[], keywords=[],
                              body=methods, decorator_list=[])
    ast.fix_missing_locations(fake_class)
    ns = {
        "asyncio": AsyncioShim, "time": time, "datetime": datetime,
        "discord": FakeDiscord, "log": SimpleNamespace(warning=lambda *a, **k: None),
    }
    exec(compile(ast.Module(body=[fake_class], type_ignores=[]),
                 "hangry_games.py", "exec"), ns)
    return ns["HangryControls"]


class HangryChatControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        AsyncioShim.created.clear()
        self.cog_type = load_hangry_controls()
        self.channel = FakeChannel()
        self.actor = FakeMember(111)
        self.other = FakeMember(222)
        self.bot_member = FakeMember(333, bot=True)
        self.guild = FakeGuild([self.actor, self.other, self.bot_member], None, self.channel)
        self.role = FakeRole(self.guild, 444, [self.actor, self.other, self.bot_member])
        self.guild.role = self.role
        self.message = FakeMessage(self.guild, self.channel, self.actor)
        self.cog = self.cog_type()
        self.cog.bot = FakeBot(self.guild, self.channel)
        self.cog.active = {}
        self.cog.lobbies = {}
        self.cog.scheduled_games = {}
        self.cog.scheduled_tasks = {}
        self.cog.schedule_lock = asyncio.Lock()
        self.cog.saves = 0
        self.cog.logs = []
        self.cog.budget_lock = asyncio.Lock()
        self.cog.budget_records = {}
        self.cog.reserved = []
        self.cog.refunds = []
        self.cog.launches = []
        self.cog.reserve_error = None
        async def save():
            self.cog.saves += 1
        async def log(gid, **kwargs):
            self.cog.logs.append((gid, kwargs))
        async def reserve(guild, sponsor, prize):
            self.cog.reserved.append((guild.id, sponsor.id, prize))
            return self.cog.reserve_error
        async def refund(gid, sponsor_id, prize, week):
            self.cog.refunds.append((gid, sponsor_id, prize, week))
        def budget_limit(member):
            return None if member.guild_permissions.administrator else 0
        def budget_record(gid, uid):
            return self.cog.budget_records.setdefault((gid, uid), {"week": "2026-W51", "spent": 0})
        async def launch(channel, players, host, prize, winner_role, *, catnip_prize=0, sponsor=None):
            self.cog.launches.append((channel.id, sorted(players), host.id, catnip_prize, sponsor.id))
            self.cog.active[channel.id] = FakeTask()
        self.cog._save = save
        self.cog._log = log
        self.cog._reserve_budget = reserve
        self.cog._refund_budget = refund
        self.cog._budget_limit = budget_limit
        self.cog._budget_record = budget_record
        self.cog._week = lambda: "2026-W51"
        self.cog.launch = launch

    async def test_ready_restores_waiting_schedules_but_never_replays_launching_ones(self):
        base = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 0,
            "run_at": time.time() + 600, "source_id": self.message.id,
        }
        self.cog.scheduled_games = {
            self.channel.id: dict(base, status="scheduled"),
            21: dict(base, channel_id=21, status="launching"),
        }
        await self.cog.on_ready()
        self.assertIn(self.channel.id, self.cog.scheduled_tasks)
        self.assertNotIn(21, self.cog.scheduled_tasks)
        self.assertEqual(len(AsyncioShim.created), 1)

    async def test_cancel_active_game_cancels_and_waits_for_runner(self):
        task = FakeTask()
        self.cog.active[self.channel.id] = task
        result = await self.cog.cancel_from_chat(self.message)
        self.assertIn("Cancelled the active Hangry Game", result)
        self.assertTrue(task.cancelled)

    async def test_preview_counts_only_non_bot_members(self):
        result = await self.cog.preview_role_game_from_chat(self.message, self.role)
        self.assertIn("2** non-bot members", result)
        self.assertIn("Enough for a game", result)

    async def test_schedule_persists_and_creates_one_task_without_charging_budget(self):
        result = await self.cog.schedule_role_game_from_chat(
            self.message, self.role, catnip_prize=2000, delay_seconds=600)
        record = self.cog.scheduled_games[self.channel.id]
        self.assertIn("Scheduled Hangry Games", result)
        self.assertEqual(record["status"], "scheduled")
        self.assertEqual(record["role_id"], self.role.id)
        self.assertEqual(record["catnip_prize"], 2000)
        self.assertGreaterEqual(record["run_at"], time.time() + 599)
        self.assertEqual(self.cog.saves, 1)
        self.assertEqual(len(AsyncioShim.created), 1)
        self.assertEqual(self.cog.reserved, [])

    async def test_schedule_rejects_insufficient_players_and_unauthorized_sponsor(self):
        self.role.members = [self.actor, self.bot_member]
        result = await self.cog.schedule_role_game_from_chat(
            self.message, self.role, catnip_prize=1000, delay_seconds=60)
        self.assertIn("at least 2", result)
        self.assertFalse(self.cog.scheduled_games)

        self.actor.guild_permissions.administrator = False
        self.actor.guild_permissions.manage_messages = False
        self.actor.guild_permissions.moderate_members = False
        result = await self.cog.schedule_role_game_from_chat(
            self.message, self.role, catnip_prize=1000, delay_seconds=60)
        self.assertIn("need Manage Messages", result)

    async def test_due_schedule_rechecks_role_and_budget_then_launches(self):
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "run_at": time.time() - 1, "source_id": self.message.id,
            "status": "scheduled",
        }
        self.cog.scheduled_tasks[self.channel.id] = asyncio.current_task()
        await self.cog._run_scheduled_game(self.channel.id)
        self.assertNotIn(self.channel.id, self.cog.scheduled_games)
        self.assertEqual(self.cog.budget_records[(self.guild.id, self.actor.id)]["spent"], 2000)
        self.assertEqual(len(self.cog.launches), 1)
        self.assertIn(self.channel.id, self.cog.active)
        self.assertNotIn(self.channel.id, self.cog.scheduled_tasks)

    async def test_due_schedule_cancels_if_role_membership_falls_below_two(self):
        self.role.members = [self.actor, self.bot_member]
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "run_at": time.time() - 1, "source_id": self.message.id,
            "status": "scheduled",
        }
        self.cog.scheduled_tasks[self.channel.id] = asyncio.current_task()
        await self.cog._run_scheduled_game(self.channel.id)
        self.assertFalse(self.cog.launches)
        self.assertFalse(self.cog.reserved)
        self.assertTrue(any("fewer than 2" in args[0] for args, _ in self.channel.sent))

    async def test_due_schedule_does_not_launch_when_weekly_budget_is_insufficient(self):
        self.cog._budget_limit = lambda member: 1000
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "run_at": time.time() - 1, "source_id": self.message.id,
            "status": "scheduled",
        }
        self.cog.scheduled_tasks[self.channel.id] = asyncio.current_task()
        await self.cog._run_scheduled_game(self.channel.id)
        self.assertFalse(self.cog.launches)
        self.assertEqual(self.cog.budget_records[(self.guild.id, self.actor.id)]["spent"], 0)
        self.assertNotIn(self.channel.id, self.cog.scheduled_games)

    async def test_failed_scheduled_launch_refunds_its_atomic_reservation(self):
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "run_at": time.time() - 1, "source_id": self.message.id,
            "status": "scheduled",
        }
        async def failed_launch(*args, **kwargs):
            raise FakeDiscord.HTTPException("launch failed")
        self.cog.launch = failed_launch
        self.cog.scheduled_tasks[self.channel.id] = asyncio.current_task()
        await self.cog._run_scheduled_game(self.channel.id)
        self.assertEqual(self.cog.budget_records[(self.guild.id, self.actor.id)]["spent"], 0)
        self.assertNotIn(self.channel.id, self.cog.scheduled_games)
        self.assertTrue(any("refunded" in args[0] for args, _ in self.channel.sent))

    async def test_cancel_scheduled_game_removes_record_and_cancels_task(self):
        task = FakeTask()
        self.cog.scheduled_tasks[self.channel.id] = task
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "run_at": time.time() + 600, "source_id": self.message.id,
            "status": "scheduled",
        }
        result = await self.cog.cancel_from_chat(self.message)
        self.assertIn("No Catnip budget was charged", result)
        self.assertTrue(task.cancelled)
        self.assertNotIn(self.channel.id, self.cog.scheduled_games)
        self.assertEqual(self.cog.saves, 1)

    async def test_cancel_refunds_a_persisted_schedule_reservation_once(self):
        self.cog.budget_records[(self.guild.id, self.actor.id)] = {
            "week": "2026-W51", "spent": 2000,
        }
        self.cog.scheduled_games[self.channel.id] = {
            "guild_id": self.guild.id, "channel_id": self.channel.id,
            "role_id": self.role.id, "host_id": self.actor.id,
            "sponsor_id": self.actor.id, "catnip_prize": 2000,
            "budget_reserved": True, "budget_week": "2026-W51",
            "run_at": time.time() + 600, "source_id": self.message.id,
            "status": "launching",
        }
        result = await self.cog.cancel_from_chat(self.message)
        self.assertIn("reserved Catnip budget was refunded", result)
        self.assertEqual(self.cog.budget_records[(self.guild.id, self.actor.id)]["spent"], 0)
        self.assertNotIn(self.channel.id, self.cog.scheduled_games)

    async def test_set_prize_changes_only_an_open_lobby(self):
        class LobbyMessage:
            def __init__(self):
                self.edits = []
            async def edit(self, **kwargs):
                self.edits.append(kwargs)
        lobby = SimpleNamespace(
            started=False, catnip_prize=0, sponsor=self.other,
            message=LobbyMessage(), embed=lambda: "updated-lobby-embed",
        )
        self.cog.lobbies[self.channel.id] = lobby
        result = await self.cog.set_lobby_prize_from_chat(self.message, 5000)
        self.assertIn("5,000 Catnip", result)
        self.assertEqual(lobby.catnip_prize, 5000)
        self.assertIs(lobby.sponsor, self.actor)
        self.assertEqual(lobby.message.edits[0]["embed"], "updated-lobby-embed")
        self.assertFalse(self.cog.reserved)

        result = await self.cog.set_lobby_prize_from_chat(self.message, 0)
        self.assertIn("Removed the Catnip prize", result)
        self.assertEqual(lobby.catnip_prize, 0)


if __name__ == "__main__":
    unittest.main()
