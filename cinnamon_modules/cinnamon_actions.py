"""Trusted, confirmed chat actions. Model output is never execution authority.

Loaded into the existing shared runtime. Parsing/types are independently
importable; Discord objects, permissions and persistence stay in this adapter.
"""
import asyncio as _ca_asyncio
import copy as _ca_copy
import datetime as _ca_datetime
import os as _ca_os
import random as _ca_random
import re as _ca_re
import time as _ca_time

from cinnamon_modules.brain_actions import (
    ActionProposal, ActionBatch, ActionValidationError, parse_action, parse_amount_amendment,
    validate_proposal, requires_confirmation, action_risk_level, requires_strong_confirmation,
    MAX_CATNIP, CONFIRM_SECONDS, SOURCE_MAX_AGE_SECONDS, RECEIPT_RETENTION_SECONDS,
)
from cinnamon_modules.brain_storage import (
    CommitResult as _CACommitResult,
    describe_action_storage_blocker as _ca_describe_storage_blocker,
)

_CA_LOCKS = {}  # existing consent-based prank locks
_CA_PENDING = {}  # (guild, requester) -> confirmation; deliberately expires on restart
_CA_RECENT_SOURCES = {}  # bounded, short-lived rejection/confirmation deduplication
_CA_PENDING_ADJUSTMENT = None  # a single uncertain writer, protected by bd_store.lock
_CA_UNDO_LOCKS = {}  # serialize reversals per original receipt
_CA_CONTEXT = {}  # short-lived, channel/requester-scoped conversational task context
_CA_CONTEXT_TTL_SECONDS = 300
_CA_IN_FLIGHT = 0


def _ca_server(gid):
    return advanced_features_data.setdefault("cinnamon_actions_v1", {}).setdefault(
        str(gid), {"play_enabled": False, "players": {}})


def _ca_settings(gid):
    return advanced_features_data.setdefault("cinnamon_actions_v2", {}).setdefault(
        str(gid), {"enabled": False})


def _ca_user(gid, uid):
    return _ca_server(gid).setdefault("players", {}).setdefault(str(uid), {"consent": False})


def _ca_receipts(gid):
    return advanced_features_data.setdefault("cinnamon_action_receipts_v1", {}).setdefault(str(gid), {})


def _ca_finalize_context(context_update, gid, source_id, proposals):
    """Remember a group grant only after every member receipt is committed."""
    if not context_update:
        return
    committed = True
    receipt_ids = []
    for index, item in enumerate(proposals, 1):
        receipt_id = f"{gid}:chat:{source_id}:batch:{index}:{item.target_user_id}"
        receipt_ids.append(receipt_id)
        record = _ca_receipts(gid).get(receipt_id)
        if not record or record.get("outcome") != "committed":
            committed = False
    payload = dict(context_update)
    payload["receipt_ids"] = list(payload.get("receipt_ids", ())) + receipt_ids
    key = tuple(payload.pop("key"))
    payload["status"] = "committed" if committed else "partial"
    payload["source_id"] = source_id
    payload["expires_at"] = _ca_time.monotonic() + _CA_CONTEXT_TTL_SECONDS
    for old_key, old_value in list(_CA_CONTEXT.items()):
        if old_value.get("expires_at", 0) <= _ca_time.monotonic():
            _CA_CONTEXT.pop(old_key, None)
    if len(_CA_CONTEXT) >= 1000:
        _CA_CONTEXT.pop(next(iter(_CA_CONTEXT)))
    _CA_CONTEXT[key] = payload


def _ca_prune_receipts(gid):
    cutoff = _ca_time.time() - RECEIPT_RETENTION_SECONDS
    records = _ca_receipts(gid)
    for key, record in list(records.items()):
        # Source messages older than five minutes are separately ineligible.
        if float(record.get("at", 0)) < cutoff:
            records.pop(key, None)


def _ca_prune_all_receipts():
    """Periodic snapshots enforce retention even in guilds with no new actions."""
    guilds = advanced_features_data.get("cinnamon_action_receipts_v1", {})
    for gid in list(guilds):
        _ca_prune_receipts(gid)


def _ca_storage_ready():
    store = globals().get("bd_store")
    return bool(store and store.ready and (
        store.durable or _ca_os.environ.get("CINNAMON_ALLOW_LOCAL_ACTIONS", "").lower() == "true"))


def _ca_storage_issue():
    return _ca_describe_storage_blocker(
        globals().get("bd_store"),
        allow_local=(
            _ca_os.environ.get("CINNAMON_ALLOW_LOCAL_ACTIONS", "").lower()
            == "true"
        ),
    )


def _ca_transactions_pending():
    store = globals().get("bd_store")
    return bool(_CA_IN_FLIGHT or _CA_PENDING_ADJUSTMENT or (
        store and (store.pending_receipt or store.status == "uncertain")))


def _ca_publish_adjustment(pending, committed):
    """Only additive updates: never restore a captured absolute balance."""
    key = (pending["gid"], pending["target_id"])
    if committed:
        if pending["add"]:
            economy_balances[key] = int(economy_balances[key]) + pending["actual"]
        _ca_receipts(pending["gid"])[pending["receipt_id"]] = pending["record"]
    elif not pending["add"]:
        economy_balances[key] = int(economy_balances[key]) + pending["actual"]


def _ca_reconcile_pending(result):
    """Storage calls this synchronously under its lock, before another snapshot."""
    global _CA_PENDING_ADJUSTMENT
    pending = _CA_PENDING_ADJUSTMENT
    if not pending or result.receipt_id != pending["receipt_id"]:
        if result.status == "committed" and result.receipt_id and result.snapshot:
            for gid, records in result.snapshot.get("advanced_features", {}).get(
                    "cinnamon_action_receipts_v1", {}).items():
                if result.receipt_id in records:
                    _ca_receipts(int(gid))[result.receipt_id] = records[result.receipt_id]
        return
    if result.status in ("committed", "failed"):
        _ca_publish_adjustment(pending, result.status == "committed")
        _CA_PENDING_ADJUSTMENT = None


def _ca_store_hook():
    bd_store.on_reconcile = _ca_reconcile_pending


def _ca_adjustment_result(status, reason="", **values):
    return {"status": status, "reason": reason, **values}


async def _ca_adjust_catnip(gid, requester_id, target_id, amount, add, source_id, *,
                           conversational=False, expected_balance=None, channel_id=None):
    """Durably adjust currency once. Caller supplies verified Discord identity.

    Credits remain unavailable until acknowledged. Debits reserve spendable funds
    before I/O. An ambiguous write blocks every later snapshot until reconciliation.
    """
    global _CA_PENDING_ADJUSTMENT, _CA_IN_FLIGHT
    if type(amount) is not int or amount <= 0 or (conversational and amount > MAX_CATNIP):
        return _ca_adjustment_result("invalid", "Catnip amount must be positive" +
            (" and no greater than 1,000,000." if conversational else "."))
    if type(add) is not bool or not str(source_id) or len(str(source_id)) > 128:
        return _ca_adjustment_result("invalid", "Invalid trusted action context.")
    _ca_store_hook()
    async with bd_store.lock:
        await bd_store.ensure_ready_locked()
        if not _ca_storage_ready():
            return _ca_adjustment_result(
                "unavailable",
                _ca_storage_issue() or "Durable storage unavailable. No action was taken.",
            )
        if conversational and not _ca_settings(gid).get("enabled", False):
            return _ca_adjustment_result("disabled", "Conversational actions are switched off.")
        guild = bot.get_guild(gid)
        if not guild:
            return _ca_adjustment_result("refused", "This server is no longer available.")
        try:
            await _ca_refresh_roles(guild)
            actor = await _ca_fresh_member(guild, requester_id)
            target = await _ca_fresh_member(guild, target_id)
        except (discord.HTTPException, AttributeError):
            return _ca_adjustment_result("refused", "Current server membership could not be verified.")
        access_check = globals().get("cinnamon_command_access_decision")
        role_decision = access_check(actor, "catnip_adjust") if callable(access_check) else None
        if role_decision is False:
            return _ca_adjustment_result("refused", "You no longer have an allowed Cinnamon Catnip Add / Remove role.")
        if not (role_decision is True or actor.id == guild.owner_id or actor.guild_permissions.administrator):
            return _ca_adjustment_result("refused", "Administrator permission or an allowed Cinnamon Catnip role is required; no adjustment was made.")
        if conversational and target.bot:
            return _ca_adjustment_result("refused", "Choose a human member of this server.")
        if conversational:
            try:
                channel = await guild.fetch_channel(channel_id)
                me = await _ca_fresh_member(guild, guild.me.id)
                permissions = channel.permissions_for(me)
            except (discord.HTTPException, AttributeError, TypeError):
                return _ca_adjustment_result("refused", "The action channel could not be verified.")
            if (channel_id in disabled_channels[gid] or not permissions.view_channel
                    or not permissions.send_messages):
                return _ca_adjustment_result("refused", "This channel is no longer available for conversational actions.")
        if conversational and not _ca_settings(gid).get("enabled", False):
            return _ca_adjustment_result("disabled", "Conversational actions were switched off.")
        _ca_prune_receipts(gid)
        receipt_id = f"{gid}:{source_id}"
        prior = _ca_receipts(gid).get(receipt_id)
        if prior:
            return _ca_adjustment_result("duplicate", "This request was already handled.", **{
                k: prior[k] for k in ("before", "after", "actual") if k in prior}, receipt_id=receipt_id)
        key = (gid, target_id)
        before = economy_balance(gid, target_id)
        if before < 0:
            log.error("Currency adjustment refused: negative stored balance in guild %s member %s", gid, target_id)
            return _ca_adjustment_result("invalid", "That stored balance is invalid. An administrator must resolve it before an adjustment.")
        if conversational and not add and expected_balance is not None and before != expected_balance:
            return _ca_adjustment_result("changed", "The balance changed. Request a fresh confirmation before removing Catnip.")
        if conversational and not add and before < amount:
            return _ca_adjustment_result("changed", "That balance no longer covers the confirmed removal. Request a new confirmation.")
        actual = amount if add else min(before, amount)
        after = before + actual if add else before - actual
        record = {"guild_id": gid, "requester_id": requester_id,
                  "requester_name": str(actor), "approver_id": requester_id,
                  "approver_name": str(actor), "target_id": target_id,
                  "target_name": str(target),
                  "action": "economy.add_catnip" if add else "economy.remove_catnip",
                  "actual": actual, "before": before, "after": after,
                  "at": _ca_time.time(), "outcome": "committed", "source_id": str(source_id)}
        pending = {"gid": gid, "target_id": target_id, "receipt_id": receipt_id,
                   "actual": actual, "add": add, "record": record}
        candidate = _ca_copy.deepcopy(_bd_encode())
        candidate["economy_balances"][f"{gid}:{target_id}"] = after
        candidate.setdefault("advanced_features", {}).setdefault(
            "cinnamon_action_receipts_v1", {}).setdefault(str(gid), {})[receipt_id] = record
        if not add:
            economy_balances[key] = after
        _CA_IN_FLIGHT += 1
        try:
            result = await bd_store.commit_locked(candidate, receipt_id=receipt_id)
        except BaseException:
            # Cancellation may occur after the backend accepted a write. Storage
            # owns the reconciliation barrier; retain the reservation if uncertain.
            if bd_store.pending_receipt == receipt_id:
                _CA_PENDING_ADJUSTMENT = pending
            else:
                _ca_publish_adjustment(pending, False)
            raise
        finally:
            _CA_IN_FLIGHT -= 1
        if result.status == "committed":
            _ca_publish_adjustment(pending, True)
        elif result.status == "uncertain":
            _CA_PENDING_ADJUSTMENT = pending
        else:
            _ca_publish_adjustment(pending, False)
        visible_after = economy_balance(gid, target_id) if result.status == "committed" else after
        return _ca_adjustment_result(result.status, result.reason, before=before,
            after=visible_after, actual=actual, receipt_id=receipt_id)


def _ca_permission_reason(guild, actor, target, action, *, me=None):
    """Re-check the real actor, target, hierarchy and bot permissions."""
    action = {"timeout": "moderation.timeout",
              "untimeout": "moderation.remove_timeout"}.get(action, action)
    if not guild or actor.guild.id != guild.id or target.guild.id != guild.id:
        return "This command can only affect a member of this server."
    slot = (
        "catnip_adjust" if action.startswith("economy.") else
        "role_changes" if action == "roles.add" else
        "hangry_games" if action.startswith("hangry.") else
        "moderation" if action.startswith("moderation.") or action in ("actions.history", "actions.undo_last") else
        None
    )
    access_check = globals().get("cinnamon_command_access_decision")
    access_decision = access_check(actor, slot) if callable(access_check) and slot else None
    if access_decision is None and slot in ("moderation", "hangry_games"):
        legacy = globals().get("cinnamon_role_has")
        legacy_key = "moderator" if slot == "moderation" else "hangry_runner"
        if callable(legacy) and legacy(actor, legacy_key):
            access_decision = True
    if access_decision is False:
        return "You don't have a Cinnamon role assigned to use this action."
    actor_policy_allowed = access_decision is True
    me = me or guild.me
    if action == "actions.history":
        if (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                or getattr(actor.guild_permissions, "manage_messages", False)
                or actor.guild_permissions.moderate_members):
            return None
        return "You need Manage Messages, Moderate Members, or Administrator to view server action history."
    if action == "actions.undo_last":
        if (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                or getattr(actor.guild_permissions, "manage_roles", False)
                or getattr(actor.guild_permissions, "manage_messages", False)
                or actor.guild_permissions.moderate_members):
            return None
        return "You need an appropriate server moderation or role-management permission to request an undo."
    if action.startswith("economy."):
        if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator):
            return "You need an allowed Cinnamon Catnip Add / Remove role or Administrator to adjust Catnip."
        return "Choose a human member of this server." if target.bot else None
    if action == "hangry.role_preview":
        return None
    if action in ("hangry.role_game", "hangry.role_schedule",
                  "hangry.cancel", "hangry.prize_set"):
        if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                or actor.guild_permissions.manage_messages
                or actor.guild_permissions.moderate_members):
            return "You need Manage Messages, Moderate Members, or Administrator to manage Hangry Games."
        return None
    if action == "roles.add":
        if not me or target.bot or target.id == guild.owner_id:
            return "That member is protected from role assignment."
        if not actor_policy_allowed and actor.id != guild.owner_id and target.top_role >= actor.top_role:
            return "You cannot manage roles for a member with an equal or higher role."
        if target.top_role >= me.top_role:
            return "Move Cinnamon's role above the target before assigning roles."
        if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                or getattr(actor.guild_permissions, "manage_roles", False)): 
            return "You need Manage Roles permission for this request."
        if not getattr(me.guild_permissions, "manage_roles", False):
            return "Cinnamon needs Manage Roles permission."
        return None
    if action in ("moderation.kick", "moderation.ban", "moderation.timeout",
                  "moderation.remove_timeout"):
        if not me or target.bot or actor.id == target.id or target.id in (guild.owner_id, me.id):
            return "That member is protected from this action."
        if target.guild_permissions.administrator or target.guild_permissions.moderate_members:
            return "Cinnamon won't apply conversational punishments to staff."
        if not actor_policy_allowed and actor.id != guild.owner_id and target.top_role >= actor.top_role:
            return "You cannot moderate someone with an equal or higher role."
        if target.top_role >= me.top_role:
            return "Move Cinnamon's role above the target before trying this."
        if action == "moderation.kick":
            if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                    or actor.guild_permissions.kick_members):
                return "You need Kick Members permission for this request."
            if not me.guild_permissions.kick_members:
                return "Cinnamon needs Kick Members permission."
        elif action == "moderation.ban":
            if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                    or actor.guild_permissions.ban_members):
                return "You need Ban Members permission for this request."
            if not me.guild_permissions.ban_members:
                return "Cinnamon needs Ban Members permission."
        else:
            if not (actor_policy_allowed or actor.id == guild.owner_id or actor.guild_permissions.administrator
                    or actor.guild_permissions.moderate_members):
                return "You need Timeout Members permission for this request."
            if not me.guild_permissions.moderate_members:
                return "Cinnamon needs Moderate Members permission."
        return None
    return "That conversational action is not supported."


async def _ca_fresh_member(guild, uid):
    # A REST refresh avoids authorizing from the old confirmation's Member.
    return await guild.fetch_member(uid)


async def _ca_refresh_roles(guild):
    """Refresh role permissions as well as membership before a protected action."""
    roles = await guild.fetch_roles()
    # discord.py stores guild roles here; Member.guild_permissions/top_role use
    # this same documented Guild role collection through its cache.
    guild._roles = {role.id: role for role in roles}


def _ca_format_duration(seconds):
    remaining = max(0, int(seconds))
    parts = []
    for unit, size in (("day", 86400), ("hour", 3600),
                       ("minute", 60), ("second", 1)):
        count, remaining = divmod(remaining, size)
        if count:
            parts.append(f"{count} {unit}{'' if count == 1 else 's'}")
    return " ".join(parts) or "0 seconds"


def _ca_action_impact(action, seconds=0, amount=0, role_name=""):
    if action == "economy.add_catnip":
        return f"Adds {amount:,} Catnip to the member's balance."
    if action == "economy.remove_catnip":
        return f"Removes {amount:,} Catnip from the member's balance."
    if action == "moderation.timeout":
        return f"Prevents the member from sending messages for {_ca_format_duration(seconds)}."
    if action == "moderation.remove_timeout":
        return "Removes the member's current timeout."
    if action == "roles.add":
        return f"Assigns the **{role_name or 'selected'}** role to the member."
    if action == "moderation.kick":
        return "Removes the member from this server. They may be able to rejoin."
    if action == "moderation.ban":
        return "Bans the member from this server. Rejoining requires an unban."
    return "No action details are available."


def _ca_action_label(action, seconds=0, amount=0, role_name=""):
    if action in ("timeout", "moderation.timeout"):
        return f"Time out for {_ca_format_duration(seconds)}"
    if action in ("untimeout", "moderation.remove_timeout"):
        return "Remove timeout"
    if action == "economy.add_catnip":
        return f"Add {amount:,} Catnip"
    if action == "economy.remove_catnip":
        return f"Remove {amount:,} Catnip"
    if action == "moderation.kick":
        return "Kick member"
    if action == "moderation.ban":
        return "Ban member"
    if action == "roles.add":
        return f"Add role {role_name or 'selected role'}"
    raise ValueError("Disallowed action")


async def _ca_record_moderation(gid, receipt_id, record, *, initial=False):
    """Record status before/after Discord independently of the best-effort log."""
    _ca_store_hook()
    async with bd_store.lock:
        await bd_store.ensure_ready_locked()
        if not _ca_storage_ready():
            return None
        _ca_prune_receipts(gid)
        if initial and receipt_id in _ca_receipts(gid):
            return _CACommitResult("failed", "An execution receipt already exists.", receipt_id=receipt_id)
        candidate = _ca_copy.deepcopy(_bd_encode())
        candidate.setdefault("advanced_features", {}).setdefault(
            "cinnamon_action_receipts_v1", {}).setdefault(str(gid), {})[receipt_id] = record
        result = await bd_store.commit_locked(candidate, receipt_id=receipt_id)
        if result.status == "committed":
            _ca_receipts(gid)[receipt_id] = record
        return result


def _ca_recent_records(records, limit=10):
    if type(limit) is not int or not 1 <= limit <= 25:
        limit = 10
    valid = [
        (str(receipt_id), record)
        for receipt_id, record in records.items()
        if isinstance(record, dict) and type(record.get("at")) in (int, float)
    ]
    return sorted(valid, key=lambda item: float(item[1].get("at", 0)), reverse=True)[:limit]


def _ca_latest_member_action(records, requester_id):
    eligible = [
        (str(receipt_id), record)
        for receipt_id, record in records.items()
        if isinstance(record, dict)
        and record.get("requester_id") == requester_id
        and record.get("outcome") == "committed"
        and not str(record.get("action", "")).startswith("actions.")
        and type(record.get("at")) in (int, float)
    ]
    return max(eligible, key=lambda item: float(item[1].get("at", 0))) if eligible else (None, None)


def _ca_undo_reason(record):
    if not isinstance(record, dict) or record.get("outcome") != "committed":
        return "Only a completed action can be undone."
    if record.get("undone_at") or record.get("undo_receipt_id"):
        return "That action has already been undone."
    action = record.get("action")
    if action in ("economy.add_catnip", "economy.remove_catnip"):
        return None if type(record.get("actual")) is int and record["actual"] > 0 else "The Catnip receipt has no valid amount."
    if action == "roles.add":
        return None if type(record.get("target_role_id")) is int and record["target_role_id"] > 0 else "The role receipt is incomplete."
    if action == "moderation.timeout":
        return None if isinstance(record.get("timeout_until"), str) else "This timeout predates safe undo tracking."
    return "The latest action cannot be safely reversed automatically."


def _ca_history_records(gid, limit=10):
    _ca_prune_receipts(gid)
    return _ca_recent_records(_ca_receipts(gid), limit=limit)



async def _ca_perform_undo(gid, requester_id, channel_id, original_receipt_id, request_id):
    """Reverse one eligible receipt once, with fresh authority and durable intent."""
    lock = _CA_UNDO_LOCKS.setdefault((gid, original_receipt_id), _ca_asyncio.Lock())
    async with lock:
        _ca_store_hook()
        async with bd_store.lock:
            await bd_store.ensure_ready_locked()
        if not _ca_storage_ready():
            return "Durable storage is unavailable. No reversal was attempted."
        _ca_prune_receipts(gid)

        original = _ca_copy.deepcopy(_ca_receipts(gid).get(original_receipt_id))
        if not original or original.get("requester_id") != requester_id:
            return "I couldn't verify that this is your original action."
        reason = _ca_undo_reason(original)
        if reason:
            return reason
        prior_undo = next((item for item in _ca_receipts(gid).values()
                           if isinstance(item, dict) and item.get("undo_of") == original_receipt_id
                           and item.get("outcome") in ("executing", "uncertain")), None)
        if prior_undo:
            return "A previous reversal has an uncertain result. Check the audit log before trying again."
        completed_undo = next((item for item in _ca_receipts(gid).values()
                               if isinstance(item, dict) and item.get("undo_of") == original_receipt_id
                               and item.get("outcome") == "committed"), None)
        if completed_undo:
            original["undone_at"] = original.get("undone_at") or _ca_time.time()
            original["undo_receipt_id"] = completed_undo.get("undo_receipt_id")
            await _ca_record_moderation(gid, original_receipt_id, original)
            return "That action has already been reversed."
        guild = bot.get_guild(gid)
        if not guild:
            return "This server is no longer available."
        try:
            await _ca_refresh_roles(guild)
            actor = await _ca_fresh_member(guild, requester_id)
            target = await _ca_fresh_member(guild, int(original.get("target_id", 0)))
            me = await _ca_fresh_member(guild, guild.me.id)
            channel = await guild.fetch_channel(channel_id)
        except (discord.HTTPException, AttributeError, TypeError, ValueError):
            return "I couldn't refresh the server state. No reversal was attempted."

        action = original.get("action")
        problem = _ca_permission_reason(guild, actor, target, action, me=me)
        permissions = channel.permissions_for(me)
        if (not _ca_settings(gid).get("enabled", False)
                or channel_id in disabled_channels[gid]
                or not permissions.view_channel or not permissions.send_messages):
            problem = "Conversational actions or this channel are no longer available."
        if problem:
            return "⛔ " + problem

        if action.startswith("economy."):
            undo_source = f"undo:{original_receipt_id}"
            result = await _ca_adjust_catnip(
                gid, actor.id, target.id, int(original["actual"]),
                action == "economy.remove_catnip", undo_source,
                conversational=True, channel_id=channel_id,
            )
            if result["status"] not in ("committed", "duplicate"):
                return result.get("reason") or f"The Catnip reversal was {result['status']}."
            undo_receipt_id = result.get("receipt_id", f"{gid}:{undo_source}")
            undo_record = _ca_copy.deepcopy(_ca_receipts(gid).get(undo_receipt_id, {}))
            if undo_record:
                undo_record.update({
                    "action": "actions.undo", "undo_of": original_receipt_id,
                    "undo_receipt_id": undo_receipt_id, "original_action": action,
                })
                await _ca_record_moderation(gid, undo_receipt_id, undo_record)
            original["undone_at"] = _ca_time.time()
            original["undo_receipt_id"] = undo_receipt_id
            saved = await _ca_record_moderation(gid, original_receipt_id, original)
            detail = (f"Reversed {original['actual']:,} Catnip for {target.display_name}. "
                      f"New balance: {result.get('after', economy_balance(gid, target.id)):,}.")
            if not saved or saved.status != "committed":
                detail += " The reversal happened, but its original-history marker needs storage reconciliation."
            await send_log(gid, title="Cinnamon action reversed", category="economy", fields=[
                ("Requested by", f"{actor} ({actor.id})"),
                ("Target", f"{target} ({target.id})"),
                ("Original action", action), ("Amount", f"{original['actual']:,} Catnip"),
                ("Original receipt", original_receipt_id),
                ("Undo receipt", str(original.get("undo_receipt_id", ""))),
            ])
            return detail

        undo_receipt_id = f"{gid}:undo:{original_receipt_id}:{request_id}"
        existing = _ca_receipts(gid).get(undo_receipt_id)
        if existing:
            return "This reversal request already has a receipt. Check the action history before retrying."
        undo_record = {
            "guild_id": gid, "requester_id": actor.id, "requester_name": str(actor),
            "approver_id": actor.id, "approver_name": str(actor),
            "target_id": target.id, "target_name": str(target),
            "action": "actions.undo", "undo_of": original_receipt_id,
            "original_action": action, "undo_receipt_id": undo_receipt_id,
            "at": _ca_time.time(), "outcome": "executing", "source_id": str(request_id),
        }
        prepared = await _ca_record_moderation(gid, undo_receipt_id, undo_record, initial=True)
        if not prepared or prepared.status != "committed":
            return "I couldn't durably record the reversal. No Discord change was attempted."

        outcome, detail = "refused", "The original action could not be safely reversed."
        try:
            await _ca_refresh_roles(guild)
            actor = await _ca_fresh_member(guild, requester_id)
            target = await _ca_fresh_member(guild, int(original["target_id"]))
            me = await _ca_fresh_member(guild, guild.me.id)
            channel = await guild.fetch_channel(channel_id)
            permissions = channel.permissions_for(me)
            problem = _ca_permission_reason(guild, actor, target, action, me=me)
            if (not _ca_settings(gid).get("enabled", False)
                    or channel_id in disabled_channels[gid]
                    or not permissions.view_channel or not permissions.send_messages):
                problem = "Conversational actions or this channel are no longer available."
            if problem:
                detail = problem
            elif action == "roles.add":
                role = guild.get_role(int(original["target_role_id"]))
                if (not role or role.is_default() or role.managed
                        or role >= me.top_role
                        or (actor.id != guild.owner_id and role >= actor.top_role)):
                    detail = "The original role is no longer below the current role hierarchy."
                elif role not in target.roles:
                    detail = "The member no longer has that role; no change was needed."
                else:
                    await target.remove_roles(
                        role, reason=f"Cinnamon undo; requester {actor.id}; receipt {undo_receipt_id}")
                    outcome = "committed"
                    detail = f"Removed **{role.name}** from {target.display_name}."
            elif action == "moderation.timeout":
                try:
                    expected = _ca_datetime.datetime.fromisoformat(original["timeout_until"])
                    actual = target.timed_out_until
                    matches_original = bool(
                        actual and abs((actual - expected).total_seconds()) <= 2)
                except (TypeError, ValueError):
                    matches_original = False
                if not matches_original:
                    detail = "The member's current timeout no longer matches the timeout Cinnamon created."
                else:
                    await target.timeout(
                        None, reason=f"Cinnamon undo; requester {actor.id}; receipt {undo_receipt_id}")
                    outcome = "committed"
                    detail = f"Removed the timeout originally set on {target.display_name}."
        except discord.Forbidden:
            outcome, detail = "failed", "Discord refused the reversal. Check permissions and role hierarchy."
        except (discord.HTTPException, _ca_asyncio.TimeoutError, OSError):
            outcome, detail = "uncertain", "The reversal result is uncertain. Check the audit log; do not retry blindly."

        undo_record = dict(undo_record, outcome=outcome)
        undo_saved = await _ca_record_moderation(gid, undo_receipt_id, undo_record)
        if outcome == "committed":
            original["undone_at"] = _ca_time.time()
            original["undo_receipt_id"] = undo_receipt_id
            original_saved = await _ca_record_moderation(gid, original_receipt_id, original)
            if not original_saved or original_saved.status != "committed":
                detail += " The reversal happened, but the original-history marker needs reconciliation."
        if not undo_saved or undo_saved.status != "committed":
            detail += " The reversal receipt needs storage reconciliation."
        await send_log(gid, title="Cinnamon action reversal", category=(
            "roles" if action == "roles.add" else "moderation"), fields=[
                ("Requested by", f"{actor} ({actor.id})"),
                ("Target", f"{target} ({target.id})"),
                ("Original action", action), ("Outcome", outcome),
                ("Original receipt", original_receipt_id), ("Undo receipt", undo_receipt_id),
            ])
        return detail



async def _ca_admin_catnip_command(interaction, member, amount, add):
    """Existing slash entrypoints retain their names and direct invocation."""
    if type(amount) is not int or amount <= 0:
        return await cinnamon_send(interaction, "❌ Amount must be greater than 0.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    try:
        await _ca_refresh_roles(interaction.guild)
        actor = await _ca_fresh_member(interaction.guild, interaction.user.id)
        target = await _ca_fresh_member(interaction.guild, member.id)
    except (discord.HTTPException, AttributeError):
        return await cinnamon_send(interaction, "❌ Current server membership could not be verified. No adjustment was made.", ephemeral=True)
    if not (actor.id == interaction.guild.owner_id or actor.guild_permissions.administrator):
        return await cinnamon_send(interaction, "❌ You need current Administrator permission. No adjustment was made.", ephemeral=True)
    result = await _ca_adjust_catnip(interaction.guild.id, actor.id, target.id, amount,
                                    add, f"slash:{interaction.id}")
    if result["status"] != "committed":
        return await cinnamon_send(interaction, "⚠️ " + (result["reason"] or
            "The adjustment was not acknowledged. Check storage diagnostics before trying again."), ephemeral=True)
    await economy_log(interaction.guild.id, title="🛠️ Admin Catnip adjusted", fields=[
        ("Admin", f"{actor} ({actor.id})"), ("Member", f"{target} ({target.id})"),
        ("Amount", f"{'+' if add else '-'}{result['actual']:,} Catnip"),
        ("Balance before", str(result["before"])), ("Balance after", str(result["after"])),
        ("Receipt", result["receipt_id"])])
    await cinnamon_send(interaction,
        f"✅ {'Added' if add else 'Removed'} **{result['actual']:,} Catnip** "
        f"{'to' if add else 'from'} {target.mention}. Balance: **{result['after']:,}**.",
        ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class _CAConfirm(discord.ui.View):
    def __init__(self, gid, requester_id, target_id, action, seconds=0, *, amount=0,
                 target_role_id=0, source_id=None, channel_id=None, balance_before=None):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.gid, self.requester_id, self.target_id = gid, requester_id, target_id
        self.action, self.seconds, self.amount = action, seconds, amount
        self.target_role_id = target_role_id
        self.source_id, self.channel_id = source_id, channel_id
        self.balance_before = balance_before
        proposal = ActionProposal(action, target_id, amount=amount,
                                  seconds=seconds, target_role_id=target_role_id)
        self.strong_confirmation = requires_strong_confirmation(proposal)
        self.armed = False
        self.used = False
        self.state = "pending"
        self.expires_at = _ca_time.monotonic() + CONFIRM_SECONDS
        self.lock = _ca_asyncio.Lock()
        self.message = None

    async def interaction_check(self, interaction):
        if (not interaction.guild or interaction.guild.id != self.gid
                or interaction.user.id != self.requester_id):
            await interaction.response.send_message(
                "🐈 Only the original requesting staff member can confirm.", ephemeral=True)
            return False
        return True

    def _finish(self, state):
        self.used = True
        self.state = state
        if state != "executing" and _CA_PENDING.get((self.gid, self.requester_id)) is self:
            _CA_PENDING.pop((self.gid, self.requester_id), None)
        self.stop()

    async def on_timeout(self):
        async with self.lock:
            if self.used:
                return
            self._finish("expired")
            if self.message:
                try:
                    await self.message.edit(content="🐾 Confirmation expired. No action was taken.", embed=None, view=None)
                except discord.HTTPException:
                    pass

    @discord.ui.button(label="Confirm action", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message("This action was already handled.", ephemeral=True)
            if _ca_time.monotonic() >= self.expires_at:
                self._finish("expired")
                return await interaction.response.send_message("Confirmation expired. Request it again.", ephemeral=True)
            if self.strong_confirmation and not self.armed:
                self.armed = True
                button.label = "Confirm again"
                await interaction.response.edit_message(
                    content=("⚠️ **High-impact action.** Review the preview above. "
                             "Press **Confirm again** within the original 60-second window to execute, "
                             "or cancel. No action has been taken yet."),
                    view=self,
                )
                return
            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            try:
                await _ca_refresh_roles(guild)
                actor = await _ca_fresh_member(guild, self.requester_id)
                target = await _ca_fresh_member(guild, self.target_id)
                me = await _ca_fresh_member(guild, guild.me.id)
                channel = await guild.fetch_channel(self.channel_id)
            except (discord.HTTPException, AttributeError):
                self._finish("failed")
                return await interaction.followup.send("I couldn't refresh server permissions. No action was taken.", ephemeral=True)
            problem = _ca_permission_reason(guild, actor, target, self.action, me=me)
            permissions = channel.permissions_for(me)
            if (not _ca_settings(self.gid).get("enabled", False)
                    or self.channel_id in disabled_channels[self.gid]
                    or not permissions.view_channel or not permissions.send_messages):
                problem = "Conversational actions or this channel are no longer available."
            if problem:
                self._finish("refused")
                return await interaction.followup.send("⛔ " + problem, ephemeral=True)
            try:
                validate_proposal(ActionProposal(self.action, self.target_id, amount=self.amount,
                                                  seconds=self.seconds, target_role_id=self.target_role_id))
            except ActionValidationError as exc:
                self._finish("refused")
                return await interaction.followup.send(str(exc), ephemeral=True)
            receipt_id = f"{self.gid}:chat:{self.source_id}"
            if _ca_receipts(self.gid).get(receipt_id):
                self._finish("duplicate")
                return await interaction.followup.send("This request already has an execution receipt; it won't run again.", ephemeral=True)
            self._finish("executing")  # Cancel cannot claim success while I/O is in flight.
            confirmed_role = guild.get_role(self.target_role_id) if self.target_role_id else None
            label = _ca_action_label(self.action, self.seconds, self.amount,
                                     confirmed_role.name if confirmed_role else "")
            if self.action.startswith("economy."):
                if (self.action == "economy.remove_catnip" and
                        economy_balance(self.gid, self.target_id) != self.balance_before):
                    self._finish("changed")
                    return await interaction.followup.send("The balance changed. Request a fresh confirmation before removing Catnip.", ephemeral=True)
                result = await _ca_adjust_catnip(self.gid, actor.id, target.id, self.amount,
                    self.action == "economy.add_catnip", f"chat:{self.source_id}", conversational=True,
                    expected_balance=self.balance_before, channel_id=self.channel_id)
                self.state = result["status"]
                accepted = self.state == "committed"
                detail = (f"Balance: {result['after']:,} Catnip." if accepted else result["reason"])
            else:
                record = {"guild_id": self.gid, "requester_id": actor.id,
                          "requester_name": str(actor), "approver_id": interaction.user.id,
                          "approver_name": str(interaction.user), "target_id": target.id,
                          "target_name": str(target), "target_role_id": self.target_role_id,
                          "target_role_name": confirmed_role.name if confirmed_role else "",
                          "action": self.action, "seconds": self.seconds, "at": _ca_time.time(),
                          "outcome": "executing", "source_id": str(self.source_id)}
                prepared = await _ca_record_moderation(self.gid, receipt_id, record, initial=True)
                if not prepared or prepared.status != "committed":
                    self._finish("unavailable")
                    return await interaction.followup.send("I couldn't durably record the request. No Discord action was attempted.", ephemeral=True)
                # Recording the intent awaited storage: verify current authority
                # once more immediately before contacting Discord.
                try:
                    await _ca_refresh_roles(guild)
                    actor = await _ca_fresh_member(guild, self.requester_id)
                    target = await _ca_fresh_member(guild, self.target_id)
                    me = await _ca_fresh_member(guild, guild.me.id)
                    problem = _ca_permission_reason(guild, actor, target, self.action, me=me)
                    channel = await guild.fetch_channel(self.channel_id)
                    perms = channel.permissions_for(me)
                    if self.channel_id in disabled_channels[self.gid] or not perms.view_channel or not perms.send_messages:
                        problem = "This channel is no longer available for conversational actions."
                except (discord.HTTPException, AttributeError):
                    problem = "I couldn't verify current moderation authority."
                if not _ca_settings(self.gid).get("enabled", False):
                    problem = "Conversational actions were switched off."
                if problem:
                    self._finish("refused")
                    await _ca_record_moderation(self.gid, receipt_id, dict(record, outcome="refused"))
                    return await interaction.followup.send("⛔ " + problem + " No Discord action was attempted.", ephemeral=True)
                reason = f"Cinnamon conversational action; requester {actor.id}; approver {interaction.user.id}; receipt {receipt_id}"
                try:
                    if self.action == "roles.add":
                        role = guild.get_role(self.target_role_id)
                        if (not role or role.is_default() or role.managed
                                or role >= me.top_role
                                or (actor.id != guild.owner_id and role >= actor.top_role)):
                            raise ActionValidationError("That role is protected or above the allowed role hierarchy.")
                        await target.add_roles(role, reason=reason)
                        detail = f"Added {role.name} to {target.display_name}."
                    elif self.action == "moderation.kick":
                        await target.kick(reason=reason)
                        detail = f"Kicked {target.display_name}."
                    elif self.action == "moderation.ban":
                        await target.ban(reason=reason)
                        detail = f"Banned {target.display_name}."
                    else:
                        # Use an absolute deadline. A retry must never extend a timeout.
                        deadline = (_ca_datetime.datetime.now(_ca_datetime.timezone.utc)
                                    + _ca_datetime.timedelta(seconds=self.seconds))
                        await target.timeout(deadline if self.action == "moderation.timeout" else None,
                                              reason=reason)
                        if self.action == "moderation.timeout":
                            record["timeout_until"] = deadline.isoformat()
                        detail = ("Discord accepted the action." if self.action == "moderation.timeout"
                                  else f"Removed timeout from {target.display_name}.")
                    self.state, accepted = "committed", True
                except ActionValidationError as exc:
                    self.state, accepted, detail = "refused", False, str(exc)
                except discord.Forbidden:
                    self.state, accepted = "failed", False
                    detail = "Discord refused the action. Check permissions and role hierarchy."
                except (discord.HTTPException, _ca_asyncio.TimeoutError, OSError):
                    self.state, accepted = "uncertain", False
                    detail = "Discord's result is uncertain. Check the member and audit log; this request will not run again."
                record = dict(record, outcome=self.state)
                saved = await _ca_record_moderation(self.gid, receipt_id, record)
                if not saved or saved.status != "committed":
                    detail += " The durable receipt still needs reconciliation."
            self._finish(self.state)
            audit_fields = [("Guild ID", str(self.gid)),
                ("Requested by", f"{actor} ({actor.id})"),
                ("Approved by", f"{interaction.user} ({interaction.user.id})"),
                ("Target", f"{target} ({target.id})"), ("Action", label),
                ("Source message ID", str(self.source_id)), ("Receipt", receipt_id), ("Status", self.state)]
            if self.action.startswith("economy."):
                audit_fields.extend((name, str(result[key])) for name, key in (
                    ("Amount", "actual"), ("Balance before", "before"), ("Balance after", "after")) if key in result)
            await send_log(self.gid, title="🛡️ Cinnamon confirmed action", category=(
                "economy" if self.action.startswith("economy.") else "moderation"), fields=audit_fields)
            try:
                await interaction.message.edit(content=(
                    ("✅ Completed: " if accepted else "⚠️ Result: ") + label + " · " + detail),
                    embed=None, view=None, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
            await interaction.followup.send(("✅ " if accepted else "⚠️ ") + detail, ephemeral=True)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message("This action was already handled.", ephemeral=True)
            self._finish("cancelled")
            await interaction.response.edit_message(content="Cancelled. No action taken.", embed=None, view=None)




class _CABatchConfirm(discord.ui.View):
    """One explicit confirmation for a bounded compound action request."""
    def __init__(self, gid, requester_id, proposals, *, source_id, channel_id,
                 context_update=None):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.gid, self.requester_id = gid, requester_id
        self.proposals, self.source_id, self.channel_id = tuple(proposals), source_id, channel_id
        self.context_update = context_update
        self.strong_confirmation = requires_strong_confirmation(self.proposals)
        self.armed = False
        self.used = False
        self.state = "pending"
        self.expires_at = _ca_time.monotonic() + CONFIRM_SECONDS
        self.lock = _ca_asyncio.Lock()
        self.message = None

    async def interaction_check(self, interaction):
        if not interaction.guild or interaction.guild.id != self.gid or interaction.user.id != self.requester_id:
            await interaction.response.send_message("Only the original requester can confirm this batch.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm all actions", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message("This batch was already handled.", ephemeral=True)
            if _ca_time.monotonic() >= self.expires_at:
                self.used = True
                self.state = "expired"
                self.stop()
                if _CA_PENDING.get((self.gid, self.requester_id)) is self:
                    _CA_PENDING.pop((self.gid, self.requester_id), None)
                return await interaction.response.edit_message(
                    content="Batch confirmation expired. No actions were taken.",
                    embed=None, view=None,
                )
            if self.strong_confirmation and not self.armed:
                self.armed = True
                button.label = "Confirm again"
                await interaction.response.edit_message(
                    content=("⚠️ **High-impact batch.** Review every listed target and amount. "
                             "Press **Confirm again** within the original 60-second window to execute, "
                             "or cancel. No actions have been taken yet."),
                    view=self,
                )
                return
            self.used = True
            self.state = "executing"
            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            results = []
            # Sequential execution gives every action its own fresh authorization
            # and durable receipt. A failure stops the batch; completed items
            # are reported honestly and are never silently rolled back.
            for index, item in enumerate(self.proposals, 1):
                try:
                    await _ca_refresh_roles(guild)
                    actor = await _ca_fresh_member(guild, self.requester_id)
                    target = await _ca_fresh_member(guild, item.target_user_id)
                    me = await _ca_fresh_member(guild, guild.me.id)
                    channel = await guild.fetch_channel(self.channel_id)
                    problem = _ca_permission_reason(guild, actor, target, item.action, me=me)
                    perms = channel.permissions_for(me)
                    if (not _ca_settings(self.gid).get("enabled", False)
                            or self.channel_id in disabled_channels[self.gid]
                            or not perms.view_channel or not perms.send_messages):
                        problem = "Conversational actions or channel access changed."
                    if problem:
                        results.append(f"{index}. {target.display_name}: BLOCKED — {problem}")
                        break
                    if item.action.startswith("economy."):
                        result = await _ca_adjust_catnip(
                            self.gid, actor.id, target.id, item.amount, True,
                            f"chat:{self.source_id}:batch:{index}:{target.id}",
                            conversational=True, channel_id=self.channel_id)
                        if result["status"] != "committed":
                            results.append(f"{index}. {target.display_name}: {result['status']} — {result.get('reason','not committed')}")
                            break
                        results.append(f"{index}. Added {result['actual']:,} Catnip to {target.display_name}.")
                        await send_log(self.gid, title="Cinnamon confirmed batch Catnip action",
                            category="economy", fields=[
                                ("Requested by", f"{actor} ({actor.id})"),
                                ("Approved by", f"{actor} ({actor.id})"),
                                ("Target", f"{target} ({target.id})"),
                                ("Amount", f"{result['actual']:,} Catnip"),
                                ("Balance before", str(result.get("before", ""))),
                                ("Balance after", str(result.get("after", ""))),
                                ("Source message ID", str(self.source_id)),
                                ("Receipt", str(result.get("receipt_id", ""))),
                            ])
                    else:
                        receipt = f"{self.gid}:chat:{self.source_id}:batch:{index}:{target.id}"
                        batch_role = guild.get_role(item.target_role_id) if item.action == "roles.add" else None
                        record = {"guild_id": self.gid, "requester_id": actor.id,
                                  "requester_name": str(actor), "approver_id": actor.id,
                                  "approver_name": str(actor), "target_id": target.id,
                                  "target_name": str(target), "target_role_id": item.target_role_id,
                                  "target_role_name": batch_role.name if batch_role else "",
                                  "action": item.action, "seconds": item.seconds,
                                  "at": _ca_time.time(), "outcome": "executing",
                                  "source_id": str(self.source_id)}
                        saved = await _ca_record_moderation(self.gid, receipt, record, initial=True)
                        if not saved or saved.status != "committed":
                            results.append(f"{index}. {target.display_name}: receipt unavailable; not attempted.")
                            break
                        # Refresh authorization once more after durable intent.
                        await _ca_refresh_roles(guild)
                        actor = await _ca_fresh_member(guild, self.requester_id)
                        target = await _ca_fresh_member(guild, item.target_user_id)
                        me = await _ca_fresh_member(guild, guild.me.id)
                        problem = _ca_permission_reason(guild, actor, target, item.action, me=me)
                        if item.action == "roles.add":
                            batch_role = guild.get_role(item.target_role_id)
                            if (not batch_role or batch_role.is_default() or batch_role.managed
                                    or batch_role >= me.top_role
                                    or (actor.id != guild.owner_id and batch_role >= actor.top_role)):
                                problem = "The selected role is no longer assignable at the current hierarchy."
                        if problem:
                            await _ca_record_moderation(self.gid, receipt, dict(record, outcome="refused"))
                            results.append(f"{index}. {target.display_name}: BLOCKED — {problem}")
                            break
                        try:
                            reason = (
                                f"Cinnamon confirmed batch; requester {actor.id}; "
                                f"approver {interaction.user.id}; receipt {receipt}"
                            )
                            if item.action == "roles.add":
                                role = guild.get_role(item.target_role_id)
                                if (not role or role.is_default() or role.managed
                                        or role >= me.top_role
                                        or (actor.id != guild.owner_id and role >= actor.top_role)):
                                    raise ActionValidationError("That role is no longer assignable through confirmation.")
                                await target.add_roles(role, reason=reason)
                                outcome = "committed"
                                results.append(f"{index}. Added **{role.name}** to {target.display_name}.")
                            elif item.action == "moderation.kick":
                                await target.kick(reason=reason)
                                outcome = "committed"
                                results.append(f"{index}. Kicked {target.display_name}.")
                            elif item.action == "moderation.ban":
                                await target.ban(reason=reason)
                                outcome = "committed"
                                results.append(f"{index}. Banned {target.display_name}.")
                            else:
                                deadline = (_ca_datetime.datetime.now(_ca_datetime.timezone.utc)
                                            + _ca_datetime.timedelta(seconds=item.seconds))
                                await target.timeout(deadline, reason=reason)
                                record["timeout_until"] = deadline.isoformat()
                                outcome = "committed"
                                results.append(f"{index}. Timed out {target.display_name} for {item.seconds//60}m {item.seconds%60}s.")
                        except ActionValidationError as exc:
                            outcome = "refused"
                            results.append(f"{index}. BLOCKED for {target.display_name}: {exc}")
                        except discord.Forbidden:
                            outcome = "failed"
                            results.append(f"{index}. Discord refused the action for {target.display_name}.")
                        except (discord.HTTPException, _ca_asyncio.TimeoutError, OSError):
                            outcome = "uncertain"
                            results.append(f"{index}. Action result for {target.display_name} is uncertain; check audit log.")
                        await _ca_record_moderation(self.gid, receipt, dict(record, outcome=outcome))
                        await send_log(self.gid, title="Cinnamon confirmed batch action",
                            category="roles" if item.action == "roles.add" else "moderation", fields=[
                                ("Requested by", f"{actor} ({actor.id})"),
                                ("Approved by", f"{actor} ({actor.id})"),
                                ("Target", f"{target} ({target.id})"),
                                ("Action", _ca_action_label(
                                    item.action, item.seconds, item.amount,
                                    role.name if item.action == "roles.add" and role else "")),
                                ("Duration", f"{item.seconds} seconds"
                                 if item.action == "moderation.timeout" else "—"),
                                ("Outcome", outcome),
                                ("Source message ID", str(self.source_id)),
                                ("Receipt", receipt),
                            ])
                        if outcome != "committed":
                            break
                except (discord.HTTPException, AttributeError, OSError) as exc:
                    results.append(f"{index}. Stopped: server verification/storage error ({type(exc).__name__}).")
                    break
            if self.context_update:
                _ca_finalize_context(self.context_update, self.gid,
                                     self.source_id, self.proposals)
            report = "\n".join(results)
            self.state = "completed"
            self.stop()
            if _CA_PENDING.get((self.gid, self.requester_id)) is self:
                _CA_PENDING.pop((self.gid, self.requester_id), None)
            try:
                await interaction.message.edit(content="Batch result:\n"+report, embed=None, view=None,
                                             allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
            await interaction.followup.send(report or "No actions were executed.", ephemeral=True,
                                          allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message("This batch was already handled.", ephemeral=True)
            self.used = True
            self.state = "cancelled"
            self.stop()
            if _CA_PENDING.get((self.gid, self.requester_id)) is self:
                _CA_PENDING.pop((self.gid, self.requester_id), None)
            await interaction.response.edit_message(content="Batch cancelled. No actions taken.", embed=None, view=None)

    async def on_timeout(self):
        async with self.lock:
            if self.used:
                return
            self.used = True
            self.state = "expired"
            self.stop()
            if _CA_PENDING.get((self.gid, self.requester_id)) is self:
                _CA_PENDING.pop((self.gid, self.requester_id), None)
            if self.message:
                try:
                    await self.message.edit(
                        content="Batch confirmation expired. No actions were taken.",
                        embed=None, view=None,
                    )
                except discord.HTTPException:
                    pass


class _CAUndoConfirm(discord.ui.View):
    """Requester-only confirmation for reversing one recent, eligible receipt."""
    def __init__(self, gid, requester_id, original_receipt_id, record, *,
                 source_id, channel_id):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.gid, self.requester_id = gid, requester_id
        self.original_receipt_id = original_receipt_id
        self.record = _ca_copy.deepcopy(record)
        self.source_id, self.channel_id = source_id, channel_id
        self.strong_confirmation = (
            self.record.get("action") in ("economy.add_catnip", "economy.remove_catnip")
            and int(self.record.get("actual", 0)) >= 50000
        )
        self.armed = False
        self.used = False
        self.state = "pending"
        self.expires_at = _ca_time.monotonic() + CONFIRM_SECONDS
        self.lock = _ca_asyncio.Lock()
        self.message = None

    async def interaction_check(self, interaction):
        if (not interaction.guild or interaction.guild.id != self.gid
                or interaction.user.id != self.requester_id):
            await interaction.response.send_message(
                "Only the original requester can approve this reversal.", ephemeral=True)
            return False
        return True

    def _finish(self, state):
        self.used = True
        self.state = state
        if _CA_PENDING.get((self.gid, self.requester_id)) is self:
            _CA_PENDING.pop((self.gid, self.requester_id), None)
        self.stop()

    @discord.ui.button(label="Confirm undo", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message(
                    "This reversal was already handled.", ephemeral=True)
            if _ca_time.monotonic() >= self.expires_at:
                self._finish("expired")
                return await interaction.response.edit_message(
                    content="Undo confirmation expired. No change was made.",
                    embed=None, view=None)
            if self.strong_confirmation and not self.armed:
                self.armed = True
                button.label = "Confirm again"
                await interaction.response.edit_message(
                    content=("⚠️ **High-impact reversal.** Review the original action and target. "
                             "Press **Confirm again** within the original 60-second window to reverse it. "
                             "No change has been made yet."),
                    view=self,
                )
                return
            self.state = "executing"
            await interaction.response.defer(ephemeral=True)
            try:
                detail = await _ca_perform_undo(
                    self.gid, self.requester_id, self.channel_id,
                    self.original_receipt_id, self.source_id,
                )
                state = "completed" if detail.startswith(("Reversed ", "Removed ", "That action has already")) else "not_completed"
            except (discord.HTTPException, AttributeError, OSError, TypeError, ValueError) as exc:
                detail = f"The reversal stopped safely ({type(exc).__name__}). Check action history before retrying."
                state = "uncertain"
            self._finish(state)
            try:
                await interaction.message.edit(
                    content=("Undo result: " + detail), embed=None, view=None,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                pass
            await interaction.followup.send(detail, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message(
                    "This reversal was already handled.", ephemeral=True)
            self._finish("cancelled")
            await interaction.response.edit_message(
                content="Undo cancelled. No change was made.", embed=None, view=None)

    async def on_timeout(self):
        async with self.lock:
            if self.used:
                return
            self._finish("expired")
            if self.message:
                try:
                    await self.message.edit(
                        content="Undo confirmation expired. No change was made.",
                        embed=None, view=None,
                    )
                except discord.HTTPException:
                    pass


class _CAUndoBatchConfirm(discord.ui.View):
    """Requester-only reversal of every committed receipt in a recent group grant."""
    def __init__(self, gid, requester_id, channel_id, context_key, receipt_ids, *,
                 source_id, total_amount, member_count):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.gid, self.requester_id, self.channel_id = gid, requester_id, channel_id
        self.context_key, self.receipt_ids = tuple(context_key), tuple(receipt_ids)
        self.source_id = source_id
        self.total_amount, self.member_count = int(total_amount), int(member_count)
        self.strong_confirmation = self.total_amount >= 50000
        self.armed = False
        self.used = False
        self.state = "pending"
        self.expires_at = _ca_time.monotonic() + CONFIRM_SECONDS
        self.lock = _ca_asyncio.Lock()
        self.message = None

    async def interaction_check(self, interaction):
        if (not interaction.guild or interaction.guild.id != self.gid
                or interaction.user.id != self.requester_id):
            await interaction.response.send_message(
                "Only the original requester can approve this group reversal.", ephemeral=True)
            return False
        return True

    def _finish(self, state):
        self.used = True
        self.state = state
        if _CA_PENDING.get((self.gid, self.requester_id)) is self:
            _CA_PENDING.pop((self.gid, self.requester_id), None)
        self.stop()

    @discord.ui.button(label="Confirm group undo", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message(
                    "This group reversal was already handled.", ephemeral=True)
            if _ca_time.monotonic() >= self.expires_at:
                self._finish("expired")
                return await interaction.response.edit_message(
                    content="Group undo confirmation expired. No change was made.",
                    embed=None, view=None)
            if self.strong_confirmation and not self.armed:
                self.armed = True
                button.label = "Confirm again"
                await interaction.response.edit_message(
                    content=("⚠️ **High-impact group reversal.** Review the member count and total Catnip. "
                             "Press **Confirm again** within the original 60-second window. "
                             "No changes have been made yet."),
                    view=self,
                )
                return
            self.state = "executing"
            await interaction.response.defer(ephemeral=True)
            results = []
            completed = True
            for receipt_id in reversed(self.receipt_ids):
                original = _ca_receipts(self.gid).get(receipt_id)
                if not original or original.get("outcome") != "committed":
                    continue
                if original.get("undone_at"):
                    continue
                try:
                    detail = await _ca_perform_undo(
                        self.gid, self.requester_id, self.channel_id,
                        receipt_id, self.source_id)
                except (discord.HTTPException, AttributeError, OSError, TypeError, ValueError) as exc:
                    detail = f"Stopped safely ({type(exc).__name__}). Check action history."
                results.append(detail)
                if not detail.startswith(("Reversed ", "Removed ", "That action has already")):
                    completed = False
                    break
            context = _CA_CONTEXT.get(self.context_key)
            if completed:
                _CA_CONTEXT.pop(self.context_key, None)
            elif context:
                context["status"] = "partial_undo"
            self._finish("completed" if completed else "partial")
            report = "\n".join(results) or "No remaining committed group receipts needed reversal."
            try:
                await interaction.message.edit(
                    content="Group undo result:\n" + report, embed=None, view=None,
                    allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
            await interaction.followup.send(report, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        async with self.lock:
            if self.used:
                return await interaction.response.send_message(
                    "This group reversal was already handled.", ephemeral=True)
            self._finish("cancelled")
            await interaction.response.edit_message(
                content="Group undo cancelled. No change was made.", embed=None, view=None)

    async def on_timeout(self):
        async with self.lock:
            if self.used:
                return
            self._finish("expired")
            if self.message:
                try:
                    await self.message.edit(
                        content="Group undo confirmation expired. No change was made.",
                        embed=None, view=None)
                except discord.HTTPException:
                    pass



async def _ca_execute_immediate(message, proposal, target, *, role=None, suffix=""):
    """Execute only policy-approved low-risk actions, with fresh checks and receipts."""
    guild, gid = message.guild, message.guild.id
    requester_id = message.author.id
    source = f"chat:{message.id}{suffix}"
    await _ca_refresh_roles(guild)
    actor = await _ca_fresh_member(guild, requester_id)
    target = await _ca_fresh_member(guild, target.id)
    me = await _ca_fresh_member(guild, guild.me.id)
    problem = _ca_permission_reason(guild, actor, target, proposal.action, me=me)
    if problem:
        return f"BLOCKED for {target.display_name}: {problem}"
    if proposal.action == "roles.add":
        role = guild.get_role(proposal.target_role_id)
        if (not role or role.is_default() or role.managed or role.permissions.value != 0
                or role >= me.top_role
                or (actor.id != guild.owner_id and role >= actor.top_role)):
            return f"BLOCKED: {role.name if role else 'That role'} is not an ordinary assignable decorative role."
        if role in target.roles:
            return f"{target.display_name} already has {role.name}."
    if proposal.action.startswith("economy."):
        result = await _ca_adjust_catnip(
            gid, actor.id, target.id, proposal.amount,
            proposal.action == "economy.add_catnip", source,
            conversational=True, channel_id=message.channel.id)
        if result["status"] != "committed":
            return f"NOT COMPLETED for {target.display_name}: {result.get('reason') or result['status']}."
        detail = (f"{'Added' if proposal.action == 'economy.add_catnip' else 'Removed'} "
                  f"{result['actual']:,} Catnip {'to' if proposal.action == 'economy.add_catnip' else 'from'} "
                  f"{target.display_name}. New balance: {result['after']:,}.")
        await send_log(gid, title="Cinnamon direct Catnip action", category="economy", fields=[
            ("Requested by", f"{actor} ({actor.id})"),
            ("Approved by", f"{actor} ({actor.id})"),
            ("Target", f"{target} ({target.id})"),
            ("Action", detail), ("Source message ID", str(message.id)),
            ("Receipt", result.get("receipt_id", "")),
        ])
        return detail

    receipt_id = f"{gid}:{source}"
    record = {"guild_id": gid, "requester_id": actor.id, "requester_name": str(actor),
              "approver_id": actor.id, "approver_name": str(actor),
              "target_id": target.id, "target_name": str(target),
              "target_role_id": proposal.target_role_id,
              "target_role_name": role.name if role else "",
              "action": proposal.action,
              "seconds": proposal.seconds, "at": _ca_time.time(),
              "outcome": "executing", "source_id": str(message.id)}
    prepared = await _ca_record_moderation(gid, receipt_id, record, initial=True)
    if not prepared or prepared.status != "committed":
        return "I couldn't durably record this action, so I did not attempt it."
    # Re-check after the durable intent write and immediately before Discord.
    try:
        await _ca_refresh_roles(guild)
        actor = await _ca_fresh_member(guild, requester_id)
        target = await _ca_fresh_member(guild, target.id)
        me = await _ca_fresh_member(guild, guild.me.id)
        problem = _ca_permission_reason(guild, actor, target, proposal.action, me=me)
        if proposal.action == "roles.add":
            role = guild.get_role(proposal.target_role_id)
            if (not role or role.is_default() or role.managed or role.permissions.value != 0
                    or role >= me.top_role
                    or (actor.id != guild.owner_id and role >= actor.top_role)):
                problem = "The selected role is no longer an assignable decorative role."
        if not _ca_settings(gid).get("enabled", False):
            problem = "Conversational actions were switched off."
        if problem:
            await _ca_record_moderation(gid, receipt_id, dict(record, outcome="refused"))
            return f"BLOCKED for {target.display_name}: {problem}"
        reason = f"Cinnamon direct action; requester {actor.id}; receipt {receipt_id}"
        if proposal.action == "roles.add":
            await target.add_roles(role, reason=reason)
            detail = f"Added decorative role **{role.name}** to {target.display_name}."
        elif proposal.action == "moderation.timeout":
            deadline = (_ca_datetime.datetime.now(_ca_datetime.timezone.utc)
                        + _ca_datetime.timedelta(seconds=proposal.seconds))
            await target.timeout(deadline, reason=reason)
            record["timeout_until"] = deadline.isoformat()
            detail = f"Timed out {target.display_name} for {proposal.seconds} seconds."
        else:
            await target.timeout(None, reason=reason)
            detail = f"Removed the timeout from {target.display_name}."
        outcome = "committed"
    except discord.Forbidden:
        outcome, detail = "failed", "Discord refused the action. Check Cinnamon's permissions and role hierarchy."
    except (discord.HTTPException, _ca_asyncio.TimeoutError, OSError):
        outcome, detail = "uncertain", "Discord's result is uncertain. Check the audit log before retrying."
    saved = await _ca_record_moderation(gid, receipt_id, dict(record, outcome=outcome))
    if not saved or saved.status != "committed":
        detail += " The durable receipt still needs reconciliation."
    await send_log(gid, title="Cinnamon direct moderation action",
                   category="roles" if proposal.action == "roles.add" else "moderation",
                   fields=[("Requested by", f"{actor} ({actor.id})"),
                           ("Approved by", f"{actor} ({actor.id})"),
                           ("Target", f"{target} ({target.id})"),
                           ("Action", f"Add role {role.name}" if proposal.action == "roles.add" and role else proposal.action),
                           ("Outcome", outcome),
                           ("Source message ID", str(message.id)), ("Receipt", receipt_id)])
    return detail


async def _ca_maybe_handle(message, clean_content):
    """Consume actions before model generation; never parse generated prose."""
    if not message.guild or not isinstance(message.author, discord.Member):
        return False
    gid = message.guild.id
    context_key = (gid, message.channel.id, message.author.id)
    now = _ca_time.monotonic()

    async def refuse(text):
        await message.reply("🐾 " + text, mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())

    try:
        amended_amount = parse_amount_amendment(clean_content)
    except ActionValidationError as exc:
        await refuse(str(exc))
        return True
    context_update = None
    if amended_amount is not None:
        context = _CA_CONTEXT.get(context_key)
        pending_context = _CA_PENDING.get((gid, message.author.id))
        if pending_context and pending_context.state in ("pending", "executing"):
            await refuse("There is already a pending confirmation. Cancel it and send a fresh request to change the amount.")
            return True
        if not context or context.get("expires_at", 0) <= now:
            _CA_CONTEXT.pop(context_key, None)
            await refuse("I don't have a recent completed group Catnip action in this channel to adjust.")
            return True
        if context.get("status") != "committed":
            await refuse("The previous group action did not fully complete, so I won't guess which members need an adjustment. Check the action history first.")
            return True
        if amended_amount <= int(context.get("amount", 0)):
            await refuse("Follow-up corrections can increase a recent group grant only. Use Cinnamon undo my last action to reverse a grant.")
            return True
        delta = amended_amount - int(context["amount"])
        target_ids = list(context.get("target_ids", ()))
        if not target_ids or len(target_ids) > 20:
            await refuse("The previous group target list is no longer available for a safe adjustment.")
            return True
        proposal = ActionBatch(tuple(
            ActionProposal("economy.add_catnip", uid, amount=delta)
            for uid in target_ids
        ))
        context_update = dict(context, key=context_key, amount=amended_amount)
    else:
        ids = [member.id for member in message.mentions if not bot.user or member.id != bot.user.id]
    reply_id = None
    if _ca_re.search(r"\b(?:this|that)\s+(?:member|user|person)\b", clean_content, _ca_re.I):
        ref = message.reference.resolved if message.reference else None
        if ref is None and message.reference and message.reference.message_id:
            try:
                ref = await message.channel.fetch_message(message.reference.message_id)
            except discord.HTTPException:
                pass
        if isinstance(ref, discord.Message) and not ref.author.bot and ref.guild and ref.guild.id == message.guild.id:
            reply_id = ref.author.id
    if amended_amount is None:
        try:
            proposal = parse_action(
                clean_content, requester_id=message.author.id, target_ids=ids,
                reply_target_id=reply_id,
                role_ids=[role.id for role in getattr(message, "role_mentions", ())],
                role_names={role.name: role.id for role in getattr(message.guild, "roles", ()) if getattr(role, "name", None)})
        except ActionValidationError as exc:
            await refuse(str(exc))
            return True
        if proposal is None:
            return False

    if amended_amount is None and not (
            isinstance(proposal, ActionProposal)
            and proposal.action in ("actions.history", "actions.undo_last")):
        # A new accepted instruction supersedes the previous conversational referent.
        _CA_CONTEXT.pop(context_key, None)
    role_group_id = 0
    if isinstance(proposal, ActionProposal) and proposal.action == "economy.add_catnip_role":
        group_permission = _ca_permission_reason(
            message.guild, message.author, message.author, proposal.action)
        if group_permission:
            await refuse(group_permission)
            return True
        if not getattr(message.guild, "chunked", True):
            await refuse("The server member list is still loading. Try this again once Cinnamon has the full member list.")
            return True
        group_role = message.guild.get_role(proposal.target_role_id)
        if not group_role or group_role.is_default() or group_role.managed:
            await refuse("Choose a normal server role, not @everyone or a managed role.")
            return True
        group_members = [member for member in group_role.members if not member.bot]
        if not group_members:
            await refuse(f"No non-bot members currently have **{group_role.name}**.")
            return True
        if len(group_members) > 20:
            await refuse(f"That role has {len(group_members)} eligible members. Conversational group grants are capped at 20 members per request.")
            return True
        role_group_id = group_role.id
        proposal = ActionBatch(tuple(
            ActionProposal("economy.add_catnip", member.id, amount=proposal.amount)
            for member in group_members
        ))

    proposals = proposal.actions if isinstance(proposal, ActionBatch) else (proposal,)
    if context_update is None and isinstance(proposal, ActionBatch) and proposals:
        same_grant = all(item.action == "economy.add_catnip"
                         and item.amount == proposals[0].amount for item in proposals)
        if same_grant and len(proposals) <= 20:
            context_update = {
                "key": context_key, "kind": "catnip_group_grant",
                "target_ids": [item.target_user_id for item in proposals],
                "amount": proposals[0].amount, "role_id": role_group_id,
                "channel_id": message.channel.id,
            }
    targets = []
    for item in proposals:
        target = message.guild.get_member(item.target_user_id)
        if not target:
            await refuse(f"I can't find member <@{item.target_user_id}> in this server.")
            return True
        problem = _ca_permission_reason(message.guild, message.author, target, item.action)
        if problem:
            await refuse(f"<@{target.id}>: {problem}")
            return True
        if item.action in ("roles.add", "hangry.role_game"):
            role = message.guild.get_role(item.target_role_id)
            if not role or role.is_default() or role.managed:
                await refuse("That role is not a valid, assignable role in this server.")
                return True
            if item.action == "roles.add" and (
                    role >= message.guild.me.top_role
                    or (message.author.id != message.guild.owner_id and role >= message.author.top_role)):
                await refuse("That role is protected or above the role hierarchy Cinnamon can manage.")
                return True
        targets.append(target)
    if not _ca_settings(gid).get("enabled", False):
        await refuse("Conversational actions are switched off. An Administrator can enable them with `/cinnamon-mind actions`. Existing slash commands are available.")
        return True
    _ca_store_hook()
    async with bd_store.lock:
        await bd_store.ensure_ready_locked()
    if not _ca_storage_ready():
        await refuse(
            _ca_storage_issue() or
            "Durable storage isn't ready for a confirmed action. No action was taken."
        )
        return True
    created_at = getattr(message, "created_at", None)
    if not created_at or abs((_ca_datetime.datetime.now(_ca_datetime.timezone.utc) - created_at).total_seconds()) > SOURCE_MAX_AGE_SECONDS:
        await refuse("That request is too old. Send a fresh instruction.")
        return True
    key = (gid, message.author.id)
    for source, expires in list(_CA_RECENT_SOURCES.items()):
        if expires <= now:
            _CA_RECENT_SOURCES.pop(source, None)
    source = (gid, message.id)
    if source in _CA_RECENT_SOURCES or f"{gid}:chat:{message.id}" in _ca_receipts(gid):
        return True
    pending = _CA_PENDING.get(key)
    if pending and (pending.state == "executing" or (pending.state == "pending" and pending.expires_at > now)):
        await refuse("Finish or cancel your existing confirmation first.")
        return True

    if isinstance(proposal, ActionProposal) and proposal.action == "actions.history":
        records = _ca_history_records(gid, limit=10)
        if not records:
            await message.reply("🐾 No conversational action receipts were found in the last 30 days.",
                                mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        else:
            card = discord.Embed(
                title="🐈 Cinnamon · Recent server actions",
                description="Latest recorded Catnip, role, and moderation actions. Only authorized staff can view this history.",
                color=0xD97732,
            )
            for index, (receipt_id, record) in enumerate(records, 1):
                action = record.get("action", "Unknown action")
                role_name = record.get("target_role_name", "")
                if action == "actions.undo":
                    label = "Undo previous action"
                else:
                    try:
                        label = _ca_action_label(
                            action, int(record.get("seconds", 0)),
                            int(record.get("actual", 0)), role_name)
                    except (TypeError, ValueError):
                        label = str(action)
                target_name = str(record.get("target_name") or record.get("target_id") or "Unknown target")
                requester_name = str(record.get("requester_name") or record.get("requester_id") or "Unknown requester")
                outcome = str(record.get("outcome", "unknown")).upper()
                when = _ca_datetime.datetime.fromtimestamp(
                    float(record.get("at", 0)), _ca_datetime.timezone.utc
                ).strftime("%d %b %Y · %H:%M UTC")
                card.add_field(
                    name=f"#{index} · {label}"[:256],
                    value=(f"**Target:** {target_name}\n**Requested by:** {requester_name}\n"
                           f"**Result:** {outcome} · {when}\n**Receipt:** {receipt_id}")[:1024],
                    inline=False,
                )
            card.set_footer(text="Receipt history is retained for 30 days.")
            await message.reply(embed=card, mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
        if len(_CA_RECENT_SOURCES) >= 10000:
            _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
        _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
        return True

    if isinstance(proposal, ActionProposal) and proposal.action == "actions.undo_last":
        _ca_prune_receipts(gid)
        group_context = _CA_CONTEXT.get(context_key)
        if (group_context and group_context.get("kind") == "catnip_group_grant"
                and group_context.get("expires_at", 0) <= now):
            _CA_CONTEXT.pop(context_key, None)
            await refuse("The group undo window expired. Check action history to reverse individual receipts.")
            return True
        if (group_context and group_context.get("kind") == "catnip_group_grant"
                and group_context.get("expires_at", 0) > now
                and group_context.get("status") in ("committed", "partial", "partial_undo")):
            remaining_receipts = []
            member_names = []
            member_ids = set()
            total_amount = 0
            for receipt_id in group_context.get("receipt_ids", ()):
                record = _ca_receipts(gid).get(receipt_id)
                if (record and record.get("outcome") == "committed"
                        and not record.get("undone_at")):
                    remaining_receipts.append(receipt_id)
                    total_amount += int(record.get("actual", 0))
                    member_ids.add(record.get("target_id"))
                    member_names.append(str(record.get("target_name") or record.get("target_id")))
            if remaining_receipts:
                view = _CAUndoBatchConfirm(
                    gid, message.author.id, message.channel.id, context_key,
                    remaining_receipts, source_id=message.id,
                    total_amount=total_amount,
                    member_count=len(member_ids),
                )
                names = ", ".join(dict.fromkeys(member_names[:8]))
                card = discord.Embed(
                    title="🐈 Cinnamon · Review group undo",
                    description=(f"**Group grant:** {group_context.get('amount', 0):,} Catnip per member\n"
                                 f"**Members:** {len(member_ids)}\n"
                                 f"**Committed Catnip to reverse:** {total_amount:,}\n"
                                 f"**Targets:** {names or 'Recorded group members'}\n\n"
                                 "This will reverse each still-eligible receipt from the recent group grant. "
                                 "Members who have spent too much Catnip will be skipped after a safe stop."),
                    color=0xD97732,
                )
                card.add_field(name="Risk level", value="HIGH" if total_amount >= 50000 else "ELEVATED", inline=True)
                card.add_field(name="Approval window", value="60 seconds · original requester only", inline=True)
                if total_amount >= 50000:
                    card.add_field(name="Extra safeguard", value="Two separate confirmation clicks are required.", inline=False)
                card.set_footer(text="Every member receipt is checked independently. Partial reversals are reported.")
                _CA_PENDING[key] = view
                if len(_CA_RECENT_SOURCES) >= 10000:
                    _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
                _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
                view.message = await message.reply(
                    embed=card, view=view, mention_author=False,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return True
            _CA_CONTEXT.pop(context_key, None)
            await refuse("There are no remaining committed entries from that group grant to reverse.")
            return True
        original_receipt_id, original = _ca_latest_member_action(
            _ca_receipts(gid), message.author.id)
        if not original:
            await refuse("I couldn't find a completed action from you in the recent receipt history.")
            return True
        reason = _ca_undo_reason(original)
        if reason:
            await refuse(reason)
            return True
        target_name = str(original.get("target_name") or original.get("target_id") or "Unknown target")
        action = original.get("action", "")
        amount = int(original.get("actual", 0))
        role_name = str(original.get("target_role_name", ""))
        if action == "economy.add_catnip":
            undo_impact = f"Remove {amount:,} Catnip from {target_name}."
        elif action == "economy.remove_catnip":
            undo_impact = f"Restore {amount:,} Catnip to {target_name}."
        elif action == "roles.add":
            undo_impact = f"Remove the **{role_name or 'recorded'}** role from {target_name}."
        else:
            undo_impact = f"Remove only the timeout Cinnamon set on {target_name}, if it is still the same timeout."
        card = discord.Embed(
            title="🐈 Cinnamon · Review undo request",
            description=(f"**Original action:** {_ca_action_label(action, int(original.get('seconds', 0)), amount, role_name)}\n"
                         f"**Target:** {target_name}\n**Requested by:** {message.author.display_name}\n\n"
                         f"**Proposed reversal:** {undo_impact}"),
            color=0xD97732,
        )
        card.add_field(name="Risk level", value=(
            "HIGH" if action.startswith("economy.") and amount >= 50000 else "ELEVATED"), inline=True)
        card.add_field(name="Approval window", value="60 seconds · original requester only", inline=True)
        if action.startswith("economy.") and amount >= 50000:
            card.add_field(name="Extra safeguard", value="Two separate confirmation clicks are required.", inline=False)
        card.set_footer(text="Kick, ban, and expired or replaced timeouts cannot be automatically reversed.")
        view = _CAUndoConfirm(
            gid, message.author.id, original_receipt_id, original,
            source_id=message.id, channel_id=message.channel.id,
        )
        _CA_PENDING[key] = view
        if len(_CA_RECENT_SOURCES) >= 10000:
            _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
        _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
        view.message = await message.reply(
            embed=card, view=view, mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return True

    if isinstance(proposal, ActionProposal) and proposal.action.startswith("hangry."):
        access = globals().get("cinnamon_command_access_decision")
        if callable(access) and access(message.author, "hangry_games") is False:
            await refuse("You don't have a Cinnamon role assigned to manage Hangry Games.")
            return True
        if len(_CA_RECENT_SOURCES) >= 10000:
            _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
        _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
        role = (message.guild.get_role(proposal.target_role_id)
                if proposal.target_role_id else None)
        cog = globals().get("HG_COG_INSTANCE")
        if not cog:
            cog_type = globals().get("HangryGamesCog")
            init_lock = globals().get("HG_COG_INIT_LOCK")
            if callable(cog_type) and init_lock is not None:
                async with init_lock:
                    cog = globals().get("HG_COG_INSTANCE")
                    if not cog:
                        cog = cog_type(bot)
                        await cog.async_init()
                        globals()["HG_COG_INSTANCE"] = cog
        if not cog:
            await refuse("Hangry Games isn't ready right now. Try /hangrygames role.")
            return True
        if not getattr(cog, "_data_loaded", False):
            await cog.async_init()
        try:
            if proposal.action == "hangry.role_game":
                result_text = await cog.start_role_game_from_chat(
                    message, role, proposal.amount)
            elif proposal.action == "hangry.role_preview":
                result_text = await cog.preview_role_game_from_chat(message, role)
            elif proposal.action == "hangry.role_schedule":
                result_text = await cog.schedule_role_game_from_chat(
                    message, role, proposal.amount, proposal.seconds)
            elif proposal.action == "hangry.cancel":
                result_text = await cog.cancel_from_chat(message)
            elif proposal.action == "hangry.prize_set":
                result_text = await cog.set_lobby_prize_from_chat(
                    message, proposal.amount)
            else:
                result_text = "That Hangry Games action is not supported."
        except (discord.HTTPException, AttributeError, OSError, TypeError, ValueError) as exc:
            result_text = f"Hangry Games could not complete safely ({type(exc).__name__})."
        await message.reply("🐾 " + result_text, mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
        return True
    if isinstance(proposal, ActionBatch):
        batch_role_permissions = {
            item.target_role_id: role.permissions.value
            for item in proposals
            if item.action == "roles.add"
            for role in [message.guild.get_role(item.target_role_id)]
            if role is not None
        }
        batch_risk = action_risk_level(proposals, role_permissions=batch_role_permissions)
        if batch_risk == "low" and not proposal.is_plan:
            if len(_CA_RECENT_SOURCES) >= 10000:
                _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
            _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
            results = []
            for index, (item, target) in enumerate(zip(proposals, targets), 1):
                try:
                    result_text = await _ca_execute_immediate(
                        message, item, target, suffix=f":batch:{index}:{target.id}")
                except (discord.HTTPException, AttributeError, OSError) as exc:
                    result_text = f"Stopped before action {index}: server verification failed ({type(exc).__name__})."
                results.append(result_text)
                if result_text.startswith(("BLOCKED", "NOT COMPLETED", "I couldn't")):
                    break
            if context_update:
                _ca_finalize_context(context_update, gid, message.id, proposals)
            await message.reply("\n".join(results), mention_author=False,
                                allowed_mentions=discord.AllowedMentions.none())
            return True
        view = _CABatchConfirm(gid, message.author.id, proposals, source_id=message.id,
                               channel_id=message.channel.id,
                               context_update=context_update)
        summary = "\n".join(
            (
                f"**Step {index}.** "
                f"{_ca_action_label(item.action, item.seconds, item.amount, message.guild.get_role(item.target_role_id).name if item.action == 'roles.add' and message.guild.get_role(item.target_role_id) else '')} "
                f"→ **{target.display_name}** ({target.id})"
                if proposal.is_plan else
                f"• {_ca_action_label(item.action, item.seconds, item.amount, message.guild.get_role(item.target_role_id).name if item.action == 'roles.add' and message.guild.get_role(item.target_role_id) else '')} — <@{item.target_user_id}>"
            )
            for index, (item, target) in enumerate(zip(proposals, targets), 1))
        total_catnip = sum(item.amount for item in proposals
                           if item.action == "economy.add_catnip")
        card = discord.Embed(
            title=("🐈 Cinnamon · Review action plan" if proposal.is_plan
                   else "🐈 Cinnamon · Review all requested actions"),
            description=(
                (f"Plan ID: {gid}-{message.id}\n"
                 f"Execution order: Steps run in the order shown and stop at the first failure.\n\n"
                 f"{summary}\n\n"
                 "**Nothing happens until approval.** Every target, permission and role hierarchy "
                 "will be checked again immediately before its step runs. Completed steps are not "
                 "silently rolled back if a later step fails.")
                if proposal.is_plan else
                (f"{summary}\n\n**Nothing happens until approval.** "
                 "Each item will be checked again immediately before execution.")
            ),
            color=0xD97732)
        card.add_field(name=("Plan steps" if proposal.is_plan else "Actions"),
                       value=str(len(proposals)), inline=True)
        card.add_field(name="Affected members", value=str(len({item.target_user_id for item in proposals})), inline=True)
        if total_catnip:
            card.add_field(name="Total Catnip", value=f"{total_catnip:,}", inline=True)
        if proposal.is_plan:
            card.add_field(name="Failure handling",
                           value="Stops on first failed step; completed steps remain recorded.",
                           inline=False)
        card.add_field(name="Risk level", value=batch_risk.upper(), inline=True)
        card.add_field(name="Approval window", value="60 seconds · requester only", inline=True)
        if requires_strong_confirmation(proposals):
            card.add_field(name="Extra safeguard", value="Two separate confirmation clicks are required.", inline=False)
        card.set_footer(text="Expired, cancelled, or restarted confirmations do not execute.")
        view.message = await message.reply(embed=card, view=view, mention_author=False,
                                          allowed_mentions=discord.AllowedMentions.none())
        _CA_PENDING[key] = view
        _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
        return True

    target = targets[0]
    role = (message.guild.get_role(proposal.target_role_id)
            if proposal.action == "roles.add" else None)
    automatic = not requires_confirmation(
        proposal, role_permissions=role.permissions.value if role else 0)
    if automatic:
        if len(_CA_RECENT_SOURCES) >= 10000:
            _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
        _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
        try:
            result_text = await _ca_execute_immediate(message, proposal, target, role=role)
        except (discord.HTTPException, AttributeError, OSError) as exc:
            result_text = f"I couldn't verify the server state, so I stopped ({type(exc).__name__})."
        await message.reply(result_text, mention_author=False,
                            allowed_mentions=discord.AllowedMentions.none())
        return True
    before = economy_balance(gid, target.id) if proposal.action.startswith("economy.") else None
    if proposal.action == "economy.remove_catnip" and before < proposal.amount:
        await refuse(f"That member has {before:,} Catnip. Request an amount within that balance.")
        return True
    view = _CAConfirm(gid, message.author.id, target.id, proposal.action, proposal.seconds,
        amount=proposal.amount, target_role_id=proposal.target_role_id,
        source_id=message.id, channel_id=message.channel.id, balance_before=before)
    _CA_PENDING[key] = view
    if len(_CA_RECENT_SOURCES) >= 10000:
        _CA_RECENT_SOURCES.pop(next(iter(_CA_RECENT_SOURCES)))
    _CA_RECENT_SOURCES[source] = now + SOURCE_MAX_AGE_SECONDS
    label = _ca_action_label(proposal.action, proposal.seconds, proposal.amount,
                              role.name if role else "")
    risk = action_risk_level(
        proposal,
        role_permissions={role.id: role.permissions.value} if role else None,
    )
    card = discord.Embed(title="🐈 Cinnamon · Review requested action",
        description=f"**Action:** {label}\n**Target:** {target.display_name} ({target.id})\n"
                    f"**Requester:** {message.author.display_name} ({message.author.id})\n\n"
                    "Nothing happens until the original requester approves.", color=0xD97732)
    card.add_field(name="Impact", value=_ca_action_impact(
        proposal.action, proposal.seconds, proposal.amount, role.name if role else ""), inline=False)
    card.add_field(name="Risk level", value=risk.upper(), inline=True)
    card.add_field(name="Approval window", value="60 seconds · requester only", inline=True)
    if requires_strong_confirmation(proposal):
        card.add_field(name="Extra safeguard", value="Two separate confirmation clicks are required.", inline=False)
    card.set_footer(text="Permissions and role hierarchy are refreshed before execution · expiry or restart cancels")
    try:
        view.message = await message.reply(embed=card, view=view, mention_author=False,
                                            allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        view._finish("failed")
        raise
    return True



async def _ca_maybe_prank(message):
    """Opt-in tiny timeout: <=1 per member per UTC day, at most 10 seconds."""
    if not message.guild or not isinstance(message.author, discord.Member):
        return False
    gid, member = message.guild.id, message.author
    server = _ca_server(gid)
    rec = _ca_user(gid, member.id)
    if not server.get("play_enabled", False) or not rec.get("consent", False):
        return False
    if _ca_random.random() >= 0.015:
        return False
    key = (gid, member.id)
    lock = _CA_LOCKS.setdefault(key, _ca_asyncio.Lock())
    async with lock:
        utcnow = _ca_datetime.datetime.now(_ca_datetime.timezone.utc)
        if rec.get("last_play_day") == utcnow.date().isoformat():
            return False
        me = message.guild.me
        if (not me or not me.guild_permissions.moderate_members
                or member.id == message.guild.owner_id
                or member.guild_permissions.administrator
                or member.guild_permissions.moderate_members
                or member.top_role >= me.top_role):
            return False
        if member.timed_out_until and member.timed_out_until > utcnow:
            return False
        seconds = _ca_random.randint(1, 10)
        try:
            await member.timeout(_ca_datetime.timedelta(seconds=seconds),
                reason="Cinnamon consensual mini-prank; member opted in; once per UTC day")
        except (discord.Forbidden, discord.HTTPException):
            return False
        rec["last_play_day"] = utcnow.date().isoformat()
        await bd_save_data()
        await send_log(gid,title="🐈 Consensual Cinnamon prank timeout",category="mood",
            fields=[("Member",f"{member} ({member.id})"),
                    ("Seconds",str(seconds)),("Consent","Member opted in; staff opted in server"),
                    ("Daily count","1 / UTC day")])
    await message.reply(
        f"😼 COURT OF CAT LAW! A tiny **{seconds}-second** nap sentence! "
        "You opted into my jokes, so this counts as today's one little prank. 🐾",
        mention_author=False,allowed_mentions=discord.AllowedMentions.none())
    return True


_ca_group = app_commands.Group(name="cinnamon-prank",description="Manage Cinnamon's opt-in tiny timeouts")


@_ca_group.command(name="consent",description="Allow or refuse Cinnamon's once-a-day 1–10 second joke")
@app_commands.guild_only()
async def cinnamon_prank_consent(interaction: discord.Interaction, enabled: bool):
    rec = _ca_user(interaction.guild.id, interaction.user.id)
    rec["consent"] = bool(enabled)
    await bd_save_data()
    await interaction.response.send_message(
        ("🐈 You opted in. Cinnamon might play ONE 1–10 second timeout joke per UTC day when you call her."
         if enabled else "🔒 Opted out. Cinnamon won't play timeout jokes on you."),
        ephemeral=True)


@_ca_group.command(name="enable",description="Admin: enable or disable consent-based timeout jokes for this server")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def cinnamon_prank_enable(interaction: discord.Interaction, enabled: bool):
    _ca_server(interaction.guild.id)["play_enabled"] = bool(enabled)
    await bd_save_data()
    await send_log(interaction.guild.id,title="🐈 Cinnamon prank config",category="mood",
        fields=[("Administrator",f"{interaction.user} ({interaction.user.id})"),
                ("Enabled",str(bool(enabled)))])
    await interaction.response.send_message(
        "🐈 Playful 1–10 second timeouts " + ("enabled" if enabled else "disabled") +
        ". Members must personally opt in; staff, owners and already-timed-out people are protected.",
        ephemeral=True)


@_ca_group.command(name="status",description="See whether Cinnamon's tiny timeouts are available to you")
@app_commands.guild_only()
async def cinnamon_prank_status(interaction: discord.Interaction):
    server = _ca_server(interaction.guild.id)
    member = _ca_user(interaction.guild.id,interaction.user.id)
    today = _ca_datetime.datetime.now(_ca_datetime.timezone.utc).date().isoformat()
    await interaction.response.send_message(
        f"🐈 Server enabled: **{bool(server.get('play_enabled',False))}**\n"
        f"Your consent: **{bool(member.get('consent',False))}**\n"
        f"Prank already used today: **{member.get('last_play_day')==today}**\n"
        "One per UTC day, 1–10 seconds, only when you invite Cinnamon.",
        ephemeral=True)


bot.tree.add_command(_ca_group)
