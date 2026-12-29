"""Unified per-guild Cinnamon command access policy.

A configured slot is shared by prefix commands, slash commands and
conversational adapters. Empty/unconfigured slots preserve legacy access.
Discord administrators and the guild owner retain an override; bot-side
permissions and Discord role hierarchy are never bypassed.
"""
from __future__ import annotations

import re as _cca_re
import types as _cca_types


_CCA_SLOT_LABELS = (
    ("catnip_adjust", "Catnip Add / Remove", "High-impact Catnip balance changes."),
    ("economy_changes", "Economy Changes", "Shop, trading, marketplace and economy configuration (not Catnip adjustment)."),
    ("black_market_spawn", "Black Market Spawn", "Manually publish a 20-minute Black Market drop."),
    ("role_changes", "Role Changes", "Role assignment and role-management commands."),
    ("moderation", "Moderation", "Warnings, timeouts, kicks, bans and moderation settings."),
    ("giveaways", "Giveaway Management", "Create, edit, end and reroll giveaways."),
    ("hangry_games", "Hangry Games Management", "Start, schedule and manage Hangry Games."),
    ("ticket_management", "Ticket Management", "Ticket staff and ticket configuration actions."),
    ("quest_management", "Quest Management", "Quest and challenge administration."),
    ("event_management", "Event Management", "Server events, polls and event configuration."),
    ("general_commands", "General Commands", "Other Cinnamon commands not covered above."),
)


def cinnamon_command_access_slot(command_name):
    """Map normalized prefix/slash command paths to one shared permission slot."""
    raw = str(command_name or "").strip().lower().replace("/", " ")
    tokens = [t for t in _cca_re.split(r"[^a-z0-9]+", raw) if t]
    joined = " ".join(tokens)
    if not tokens:
        return None
    # Catnip balance changes are deliberately isolated from ordinary economy.
    if ("catnip" in tokens and any(t in tokens for t in ("add", "remove", "grant", "take", "set", "adjust"))) or any(
        t in tokens for t in ("addcatnip", "removecatnip", "grantcatnip", "takecatnip")
    ):
        return "catnip_adjust"
    if "black" in tokens and "market" in tokens and any(t in tokens for t in ("spawn", "drop")):
        return "black_market_spawn"
    if any(t in tokens for t in ("role", "roles", "temprole", "levelrole", "rolebonus", "roleincome", "reactionrole", "autorole")):
        return "role_changes"
    if any(t in tokens for t in ("moderation", "moderate", "mod", "ban", "kick", "timeout", "warn", "purge", "mute", "unmute")):
        return "moderation"
    if any(t in tokens for t in ("giveaway", "giveaways")):
        return "giveaways"
    if any(t in tokens for t in ("hangry", "hangrygames")):
        return "hangry_games"
    if any(t in tokens for t in ("ticket", "tickets")):
        return "ticket_management"
    if any(t in tokens for t in ("quest", "quests", "challenge", "challenges")):
        return "quest_management"
    if any(t in tokens for t in ("event", "events", "poll", "polls", "rsvp", "confession")):
        return "event_management"
    if any(t in tokens for t in ("economy", "shop", "buy", "sell", "trade", "auction", "lottery", "marketplace", "craft", "fishing", "fish", "pets", "pet", "inventory", "balance", "daily", "work")):
        return "economy_changes"
    return "general_commands"


def _cca_legacy_role_access(member, slot):
    """Preserve pre-existing feature-role mappings when a new slot is unset."""
    legacy = {
        "economy_changes": ("economy_admin",),
        "role_changes": (),
        "moderation": ("moderator",),
        "giveaways": ("giveaway_creator",),
        "hangry_games": ("hangry_runner",),
        "ticket_management": ("ticket_staff", "ticket_admin", "shop_manager"),
        "quest_management": ("quest_manager",),
        "event_management": ("event_manager",),
        "catnip_adjust": (),  # Intentionally never inherited from Economy Administrator.
        "general_commands": (),
    }.get(slot, ())
    checker = globals().get("cinnamon_role_has")
    return bool(callable(checker) and any(checker(member, category) for category in legacy))


def _cca_config(guild_id):
    state = globals().get("advanced_features_data", {})
    root = (state or {}).get("cinnamon_role_permissions_v1", {}) or {}
    guild_cfg = root.get(str(guild_id), {}) or {}
    return guild_cfg.get("command_access", {}) or {}


def cinnamon_command_access_decision(member, slot):
    """Return True/False for configured slots, or None when no restriction exists."""
    if member is None or getattr(member, "guild", None) is None or not slot:
        return None
    guild = member.guild
    if getattr(member, "id", None) == getattr(guild, "owner_id", None):
        return True
    permissions = getattr(member, "guild_permissions", None)
    if permissions and getattr(permissions, "administrator", False):
        return True
    configured = _cca_config(guild.id).get(slot)
    if not configured:
        return None
    try:
        allowed_ids = {int(value) for value in configured}
    except (TypeError, ValueError):
        return False
    return any(getattr(role, "id", None) in allowed_ids for role in getattr(member, "roles", ()))


async def _cca_prefix_check(ctx):
    if not ctx.guild or not getattr(ctx, "author", None):
        return True
    slot = cinnamon_command_access_slot(getattr(ctx.command, "qualified_name", ""))
    decision = cinnamon_command_access_decision(ctx.author, slot)
    if decision is False:
        await ctx.send("You don't have a Cinnamon role assigned to use this command.")
        return False
    if decision is None and _cca_legacy_role_access(ctx.author, slot):
        return True
    return True


async def _cca_slash_check(tree, interaction):
    if not interaction.guild or not getattr(interaction, "user", None):
        return True
    command = getattr(interaction, "command", None)
    path = getattr(command, "qualified_name", None) or getattr(command, "name", "")
    # Slash group parents are included so the path matches prefix command paths.
    parent = getattr(command, "parent", None)
    parents = []
    while parent is not None:
        parents.append(getattr(parent, "name", ""))
        parent = getattr(parent, "parent", None)
    if parents:
        path = " ".join(reversed(parents)) + " " + path
    slot = cinnamon_command_access_slot(path)
    decision = cinnamon_command_access_decision(interaction.user, slot)
    if decision is False:
        message = "You don't have a Cinnamon role assigned to use this command."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
        return False
    if decision is None and _cca_legacy_role_access(interaction.user, slot):
        return True
    return True


# Wrap common native-permission decorators so a configured Cinnamon role
# can satisfy the actor-side requirement. When a slot is unconfigured, the
# original Discord permission requirement remains in force. Bot permissions
# and role hierarchy are checked by the underlying command implementation.
def _cca_has_required_permissions(member, required):
    permissions = getattr(member, "guild_permissions", member)
    if permissions is None:
        return False
    return all(bool(getattr(permissions, name, False)) == bool(value)
               for name, value in required.items())


def _cca_app_permissions_check(**required):
    def decorator(command):
        async def predicate(interaction):
            slot = cinnamon_command_access_slot(
                getattr(getattr(interaction, "command", None), "qualified_name", "")
            )
            decision = cinnamon_command_access_decision(interaction.user, slot)
            if decision is not None:
                return bool(decision)
            if _cca_legacy_role_access(interaction.user, slot):
                return True
            return _cca_has_required_permissions(getattr(interaction, "permissions", interaction.user), required)
        return app_commands.check(predicate)(command)
    return decorator


def _cca_prefix_permissions_check(**required):
    def decorator(command):
        async def predicate(ctx):
            slot = cinnamon_command_access_slot(
                getattr(getattr(ctx, "command", None), "qualified_name", "")
            )
            decision = cinnamon_command_access_decision(ctx.author, slot)
            if decision is not None:
                return bool(decision)
            if _cca_legacy_role_access(ctx.author, slot):
                return True
            return _cca_has_required_permissions(ctx.author, required)
        return commands.check(predicate)(command)
    return decorator


# Patch before feature modules register their decorators. These wrappers only
# replace actor-side permission gates; all bot-side permission checks remain.
app_commands.checks.has_permissions = _cca_app_permissions_check
commands.has_permissions = _cca_prefix_permissions_check
commands.has_guild_permissions = _cca_prefix_permissions_check


# Prefix commands and conversational adapters which invoke the normal prefix
# command pipeline share the same check.
bot.add_check(_cca_prefix_check)

# discord.py exposes a single global CommandTree interaction_check. Bind this
# policy to the existing tree instead of changing command callbacks/decorators.
async def _cca_tree_interaction_check(self, interaction):
    return await _cca_slash_check(self, interaction)

bot.tree.interaction_check = _cca_types.MethodType(_cca_tree_interaction_check, bot.tree)
