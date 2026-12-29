"""Cinnamon feature module.

Loaded by main.py into Cinnamon's shared runtime namespace. This is still
one Discord bot and one process; this file is not a separate bot.
Do not run this file directly.
"""

flask_app = Flask(__name__)
flask_app.secret_key = (os.environ.get("DASHBOARD_SECRET_KEY")
                        or os.environ.get("DASHBOARD_SESSION_SECRET") or os.urandom(32))


@flask_app.route("/")
def home():
    return "Cinnamon is awake and purring. 🐾"


@flask_app.get("/favicon.ico")
def favicon():
    """Browsers request this automatically; return an intentional empty icon."""
    return "", 204


def run_flask():
    port = int(os.environ.get("PORT", 8080))
    flask_app.run(host="0.0.0.0", port=port)


# ---------------------------------------------------------------------------
# Extended features: warnings, user/server info, AFK, welcome/goodbye,
# edit/delete logging, reaction roles, auto-mod, temp-bans, leveling,
# giveaways, anti-raid, and channel lock/unlock.
# ---------------------------------------------------------------------------

# --- Persistence (same Upstash-or-local-file approach as Hangry Games' data) ---

BD_DATA_FILE = os.environ.get("BOT_DATA_FILE", "cinnamon_data.json")
BD_UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL")
BD_UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN")
BD_REDIS_KEY = "cinnamon_bot_data"
from cinnamon_modules.brain_storage import (
    SnapshotStore as _BDSnapshotStore, LocalSnapshotBackend as _BDLocalBackend,
    UpstashSnapshotBackend as _BDUpstashBackend, validate_snapshot as _bd_validate_snapshot,
)
bd_store = _BDSnapshotStore(
    _BDUpstashBackend(BD_UPSTASH_URL, BD_UPSTASH_TOKEN, BD_REDIS_KEY)
    if BD_UPSTASH_URL or BD_UPSTASH_TOKEN else _BDLocalBackend(BD_DATA_FILE))
_BD_SAVE_LOCK = bd_store.lock


def _bd_encode() -> dict:
    achievement_data_local = globals().get("achievement_data", {})
    achievement_config_local = globals().get("achievement_config", {})
    quest_data_local = globals().get("quest_data", {})
    quest_config_local = globals().get("quest_config", {})
    return {
        "warnings": {f"{g}:{m}": v for (g, m), v in warnings_data.items()},
        "welcome_config": {str(k): v for k, v in welcome_config.items()},
        "goodbye_config": {str(k): v for k, v in goodbye_config.items()},
        "automod_config": {str(k): v for k, v in automod_config.items()},
        "xp_data": {f"{g}:{m}": v for (g, m), v in xp_data.items()},
        "xp_per_message": {str(g): int(v) for g, v in xp_per_message.items()},
        "xp_channels": {str(g): list(v) for g, v in xp_channels.items()},
        "reaction_role_ids": list(reaction_role_ids),
        "temp_bans": {f"{g}:{m}": v for (g, m), v in temp_bans.items()},
        "antiraid_config": {str(k): v for k, v in antiraid_config.items()},
        "case_counters": {str(k): v for k, v in case_counters.items()},
        "level_roles": {str(g): {str(l): r for l, r in v.items()} for g, v in level_roles.items()},
        "active_giveaways": {str(k): v for k, v in active_giveaways.items()},
        "active_polls": {str(k): v for k, v in active_polls.items()},
        "giveaway_history": globals().get("giveaway_history", {}),
        "giveaway_templates": {str(g): cfg for g, cfg in globals().get("giveaway_templates", {}).items()},
        "giveaway_schedules": globals().get("giveaway_schedules", {}),
        "giveaway_timed_roles": globals().get("giveaway_timed_roles", []),
        "giveaway_timed_threads": globals().get("giveaway_timed_threads", []),
        "economy_balances": {f"{g}:{u}": v for (g, u), v in economy_balances.items()},
        "economy_inventory": {f"{g}:{u}": v for (g, u), v in economy_inventory.items()},
        "economy_cooldowns": {f"{g}:{u}:{a}": v for (g, u, a), v in economy_cooldowns.items()},
        "economy_log_channels": {str(k): v for k, v in economy_log_channels.items()},
        "economy_level_rewards_claimed": {f"{g}:{u}": list(levels) for (g, u), levels in economy_level_rewards_claimed.items()},
        "economy_income_roles": {str(g): {str(r): cfg for r, cfg in roles.items()} for g, roles in economy_income_roles.items()},
        "economy_items": ECONOMY_ITEMS,
        # Versioned catalogs make administrator removals durable across restarts.
        "economy_catalog_version": 2,
        "achievement_data": {f"{g}:{u}": v for (g,u), v in achievement_data_local.items()},
        "achievement_config": {str(g): v for g,v in achievement_config_local.items()},
        "friendship_data": {f"{g}:{u}": v for (g,u),v in friendship_data.items()},
        "quest_data": {str(g): v for g,v in quest_data_local.items()},
        "quest_config": {str(g): v for g,v in quest_config_local.items()},
        "advanced_features": globals().get("advanced_features_data", {}),
        # Server configuration that should survive a restart/redeploy.
        "ai_channels": {str(k): v for k, v in ai_channels.items()},
        "disabled_channels": {str(k): list(v) for k, v in disabled_channels.items()},
        "log_channels": {str(k): v for k, v in log_channels.items()},
        "category_log_channels": {str(g): {str(c): ch for c, ch in cfg.items()} for g, cfg in category_log_channels.items()},
    }


def _bd_decode(raw: dict):
    _bd_validate_snapshot(raw)
    global warnings_data, welcome_config, goodbye_config, automod_config
    global xp_data, xp_per_message, xp_channels, reaction_role_ids, temp_bans, antiraid_config, case_counters
    global level_roles, active_giveaways, active_polls, ai_channels, disabled_channels, log_channels, category_log_channels
    global economy_balances, economy_inventory, economy_cooldowns, economy_log_channels
    global economy_level_rewards_claimed, economy_income_roles
    global achievement_data, achievement_config, friendship_data, quest_data, quest_config, advanced_features_data
    warnings_data = defaultdict(list, {tuple(map(int, k.split(":"))): v for k, v in raw.get("warnings", {}).items()})
    welcome_config = {int(k): v for k, v in raw.get("welcome_config", {}).items()}
    goodbye_config = {int(k): v for k, v in raw.get("goodbye_config", {}).items()}
    automod_config = {int(k): v for k, v in raw.get("automod_config", {}).items()}
    ai_channels = {int(k): v for k, v in raw.get("ai_channels", {}).items()}
    disabled_channels = defaultdict(set, {int(g): set(map(int, ids)) for g, ids in raw.get("disabled_channels", {}).items()})
    log_channels = {int(k): v for k, v in raw.get("log_channels", {}).items()}
    category_log_channels = {int(g): dict(cfg) for g, cfg in raw.get("category_log_channels", {}).items()}
    xp_data = {tuple(map(int, k.split(":"))):v for k, v in raw.get("xp_data", {}).items()}
    xp_per_message = {int(g): int(v) for g, v in raw.get("xp_per_message", {}).items()}
    xp_channels = defaultdict(set, {int(g): set(map(int, ids)) for g, ids in raw.get("xp_channels", {}).items()})
    reaction_role_ids = set(raw.get("reaction_role_ids", []))
    temp_bans = {tuple(map(int, k.split(":"))): v for k, v in raw.get("temp_bans", {}).items()}
    antiraid_config = {int(k): v for k, v in raw.get("antiraid_config", {}).items()}
    case_counters = {int(k): v for k, v in raw.get("case_counters", {}).items()}
    level_roles = {int(g): {int(l): r for l, r in v.items()} for g, v in raw.get("level_roles", {}).items()}
    active_giveaways = {int(k): v for k, v in raw.get("active_giveaways", {}).items()}
    active_polls = {int(k): v for k, v in raw.get("active_polls", {}).items()}
    globals()["giveaway_history"] = raw.get("giveaway_history", {}) if isinstance(raw.get("giveaway_history", {}), dict) else {}
    globals()["giveaway_templates"] = {int(g): cfg for g, cfg in raw.get("giveaway_templates", {}).items() if str(g).isdigit()}
    globals()["giveaway_schedules"] = raw.get("giveaway_schedules", {}) if isinstance(raw.get("giveaway_schedules", {}), dict) else {}
    globals()["giveaway_timed_roles"] = raw.get("giveaway_timed_roles", []) if isinstance(raw.get("giveaway_timed_roles", []), list) else []
    globals()["giveaway_timed_threads"] = raw.get("giveaway_timed_threads", []) if isinstance(raw.get("giveaway_timed_threads", []), list) else []
    economy_balances = {tuple(map(int, k.split(":"))): v for k, v in raw.get("economy_balances", {}).items()}
    economy_inventory = {tuple(map(int, k.split(":"))): v for k, v in raw.get("economy_inventory", {}).items()}
    economy_cooldowns = {}
    for k, v in raw.get("economy_cooldowns", {}).items():
        # Actions such as income:<role_id> and give:<member_id> contain colons.
        parts = k.split(":", 2)
        if len(parts) == 3:
            economy_cooldowns[(int(parts[0]), int(parts[1]), parts[2])] = v
    economy_log_channels = {int(k): v for k, v in raw.get("economy_log_channels", {}).items()}
    economy_level_rewards_claimed = {}
    for k, levels in raw.get("economy_level_rewards_claimed", {}).items():
        parts = k.split(":")
        if len(parts) == 2:
            economy_level_rewards_claimed[(int(parts[0]), int(parts[1]))] = [int(x) for x in levels]
    economy_income_roles = {int(g): {int(r): cfg for r, cfg in roles.items()} for g, roles in raw.get("economy_income_roles", {}).items()}
    # Older snapshots predate some built-in items. Migrate those once, then
    # treat the saved catalog as authoritative so administrator removals stay removed.
    saved_items = raw.get("economy_items")
    catalog_version = int(raw.get("economy_catalog_version", 0) or 0)
    current_defaults = {
        key: dict(value) for key, value in ECONOMY_ITEMS.items()
        if isinstance(value, dict)
    }
    if isinstance(saved_items, dict):
        ECONOMY_ITEMS.clear()
        ECONOMY_ITEMS.update(saved_items)
        if saved_items and catalog_version < 2:
            for item_id, default_item in current_defaults.items():
                if item_id not in ECONOMY_ITEMS:
                    ECONOMY_ITEMS[item_id] = dict(default_item)
        # Saved catalogs are authoritative after the one-time built-in migration.
        # GAG metadata is repaired without restoring removed entries in current catalogs.
        gag_defaults = globals().get("GAG_SERVICE_ITEMS", {})
        if saved_items and isinstance(gag_defaults, dict):
            for gag_id, gag_item in gag_defaults.items():
                current = ECONOMY_ITEMS.get(gag_id)
                if current is None and catalog_version < 2:
                    ECONOMY_ITEMS[gag_id] = dict(gag_item)
                elif isinstance(current, dict):
                    for field, value in gag_item.items():
                        if field not in {"category", "service_type"}:
                            current.setdefault(field, value)
                    # Only migrate snapshots that never stored a category.
                    # An explicit General/custom category means an admin turned
                    # off Grow a Garden eligibility and must survive restart.
                    if "category" not in current:
                        current["category"] = "grow_a_garden"
                    if current.get("category") == "grow_a_garden":
                        current.setdefault("service_type", "grow_a_garden")
                    elif current.get("service_type") == "grow_a_garden":
                        current.pop("service_type", None)
    else:
        # Migrate only legacy/default catalogs. Explicitly saved prices are
        # administrator choices and may validly be below these default floors.
        price_floor_defaults = {"tuna":1000,"treat":1000,"churu":1500,"catnip_ball":2000,"fish":2500}
        for item_id, minimum in price_floor_defaults.items():
            if item_id in ECONOMY_ITEMS:
                ECONOMY_ITEMS[item_id]["price"] = max(int(ECONOMY_ITEMS[item_id].get("price",minimum)), minimum)
        for item_id, item in ECONOMY_ITEMS.items():
            if isinstance(item, dict): item["price"] = max(1000, int(item.get("price",1000)))
    achievement_data = {}
    for k,v in raw.get("achievement_data", {}).items():
        parts=k.split(":")
        if len(parts)==2:
            achievement_data[(int(parts[0]),int(parts[1]))]=v
    achievement_config = {int(g):v for g,v in raw.get("achievement_config", {}).items()}
    friendship_data = {}
    for k,v in raw.get("friendship_data", {}).items():
        parts=k.split(":")
        if len(parts)==2: friendship_data[(int(parts[0]),int(parts[1]))]=v
    quest_data = {int(g):v for g,v in raw.get("quest_data", {}).items()}
    quest_config = {int(g):v for g,v in raw.get("quest_config", {}).items()}
    # Update IN PLACE: advanced_economy.py keeps a reference to this same dict,
    # so rebinding the name here would silently detach it and lose box/market data.
    _af_raw = raw.get("advanced_features", {})
    advanced_features_data.clear()
    advanced_features_data.update(_af_raw if isinstance(_af_raw, dict) else {})
    for _af_key_name in ("mystery_boxes", "crafted_counts", "mystery_opened", "black_market_purchases"):
        advanced_features_data.setdefault(_af_key_name, {})
    # Reapply administrator-managed recipes after restoring the Upstash snapshot.
    # Module imports happen before bd_load_data, so doing this here is essential
    # for custom recipes to survive a restart/redeploy.
    _recipes = globals().get("CRAFTING_RECIPES")
    if isinstance(_recipes, dict):
        for _recipe_id in advanced_features_data.get("disabled_crafting_recipes_v1", []):
            _recipes.pop(str(_recipe_id), None)
        _custom_recipes = advanced_features_data.get("custom_crafting_recipes_v1", {})
        if isinstance(_custom_recipes, dict):
            for _recipe_id, _recipe in _custom_recipes.items():
                if isinstance(_recipe, dict):
                    _recipes[str(_recipe_id)] = dict(_recipe)
async def bd_load_data():
    """Load only a validated snapshot; an unavailable store never means fresh data."""
    result = await bd_store.load()
    if not result:
        log.error("Bot snapshot load unavailable; persistence writes disabled")
        return result
    try:
        _bd_decode(result.snapshot)
    except (ValueError, TypeError, KeyError, AttributeError):
        bd_store.disable("Snapshot application failed")
        log.error("Bot snapshot validation failed; persistence writes disabled")
        from cinnamon_modules.brain_storage import CommitResult
        return CommitResult("unavailable", "Snapshot application failed")
    return result


async def bd_save_data():
    """Persist an ordered snapshot and return a truthful, non-raising result.

    Legacy callers may ignore the result. Trusted actions must inspect it. No
    writes occur after a failed startup load, conflicting writer, or unresolved
    business transaction. Reconciliation publishes live deltas before encoding.
    """
    async with bd_store.lock:
        available = await bd_store.ensure_ready_locked()
        if not available:
            log.error("Bot snapshot save blocked (%s)", available.status)
            return available
        try:
            prune_receipts = globals().get("_ca_prune_all_receipts")
            if callable(prune_receipts):
                prune_receipts()
            result = await bd_store.commit_locked(_bd_encode())
        except (ValueError, TypeError, KeyError, AttributeError):
            from cinnamon_modules.brain_storage import CommitResult
            result = CommitResult("failed", "Snapshot encoding failed")
        if not result:
            log.error("Bot snapshot save failed (%s)", result.status)
        return result


def dashboard_state_provider() -> dict:
    """Expose live bot state to the Flask dashboard without copying mutable data."""
    hg = bot.get_cog("HangryGamesCog")
    return {
        "warnings_data": warnings_data, "welcome_config": welcome_config,
        "goodbye_config": goodbye_config, "automod_config": automod_config,
        "xp_data": xp_data, "xp_per_message": xp_per_message, "xp_channels": xp_channels, "level_roles": level_roles, "antiraid_config": antiraid_config,
        "active_giveaways": active_giveaways, "active_polls": active_polls, "economy_balances": economy_balances,
        "giveaway_history": globals().get("giveaway_history", {}),
        "giveaway_templates": globals().get("giveaway_templates", {}),
        "giveaway_schedules": globals().get("giveaway_schedules", {}),
        "giveaway_timed_roles": globals().get("giveaway_timed_roles", []),
        "giveaway_timed_threads": globals().get("giveaway_timed_threads", []),
        "economy_inventory": economy_inventory,
        "economy_log_channels": economy_log_channels, "economy_income_roles": economy_income_roles,
        "ECONOMY_ITEMS": ECONOMY_ITEMS, "achievement_data": achievement_data, "friendship_data": friendship_data, "quest_data": quest_data,
        "CRAFTING_RECIPES": globals().get("CRAFTING_RECIPES", {}),
        "BD_UPSTASH_URL": BD_UPSTASH_URL, "BD_UPSTASH_TOKEN": BD_UPSTASH_TOKEN,
        "BOX_TIERS": globals().get("BOX_TIERS", {}),
        "BOX_RARE_ITEM_POOL": globals().get("BOX_RARE_ITEM_POOL", []),
        "ECONOMY_BUILTIN_DEFAULTS": globals().get("ECONOMY_BUILTIN_DEFAULTS", {}),
        "ECONOMY_DAILY_REWARD": ECONOMY_DAILY_REWARD, "ECONOMY_WORK_MIN": ECONOMY_WORK_MIN,
        "ECONOMY_WORK_MAX": ECONOMY_WORK_MAX, "ECONOMY_WORK_COOLDOWN": ECONOMY_WORK_COOLDOWN,
        # Read-only definitions/status exposed to the dashboard. Commands remain Discord-only.
        "ACHIEVEMENTS": globals().get("ACHIEVEMENTS", {}),
        "SECRET_ACHIEVEMENTS": globals().get("SECRET_ACHIEVEMENTS", {}),
        "ADMIN_ACHIEVEMENT": globals().get("ADMIN_ACHIEVEMENT", {}),
        "DAILY_QUESTS": globals().get("DAILY_QUESTS", {}),
        "WEEKLY_QUESTS": globals().get("WEEKLY_QUESTS", {}),
        "QUEST_SHOP": globals().get("QUEST_SHOP", {}),
        "ai_channels": ai_channels, "log_channels": log_channels,
        "category_log_channels": category_log_channels,
        "BD_UPSTASH_URL": BD_UPSTASH_URL, "BD_UPSTASH_TOKEN": BD_UPSTASH_TOKEN,
        "bd_save_data": bd_save_data, "send_log": send_log,
        "audit_recent": globals().get("audit_recent"), "audit_storage_status": globals().get("audit_storage_status"),
        "recall_guild_data": recall_guild_data,
        "level_from_xp": level_from_xp, "giveaway_embed": _giveaway_embed,
        "giveaway_view": GiveawayView, "finish_giveaway": finish_giveaway,
        "cancel_giveaway": cancel_giveaway, "create_giveaway": _create_giveaway,
        "validate_giveaway_config": _validate_giveaway_config,
        "hg_cog": hg,
        # Guild-scoped Cinnamon Mind, Wildlands, Hangry and merchant state.
        "advanced_features_data": advanced_features_data,
        "bot": bot,
        "active_polls": globals().get("active_polls", {}),
        "companion_profiles": advanced_features_data.get("companion_profiles_v1", {}),
        "marketplace_state": advanced_features_data.get("player_market_v1", {}),
        "auction_state": advanced_features_data.get("player_auctions_v1", {}),
        "CinnamonVerificationView": globals().get("CinnamonVerificationView"),
        "ModerationAppealView": globals().get("ModerationAppealView"),
        "ModerationAppealPortalView": globals().get("ModerationAppealPortalView"),
        "submit_moderation_appeal": globals().get("_mc_submit_appeal_web"),
        "CommunityEventView": globals().get("CommunityEventView"),
        "brain_storage": {"ready": bd_store.ready, "durable": bd_store.durable,
                          "status": bd_store.status, "pending": bool(bd_store.pending_receipt)},
        "cinnamon_brain": advanced_features_data.setdefault("cinnamon_brain_v1", {}),
        "cinnamon_trusted_actions": advanced_features_data.setdefault("cinnamon_actions_v2", {}),
        "cinnamon_social": advanced_features_data.setdefault("cinnamon_social_v1", {}),
        "cinnamon_actions": advanced_features_data.setdefault("cinnamon_actions_v1", {}),
        "cinnamon_moods": advanced_features_data.setdefault("cinnamon_mood_v1", {}),
        "cinnamon_wildlands_fishing": advanced_features_data.setdefault("wildlands_fishing_v1", {}),
        "cinnamon_wildlands_story": advanced_features_data.setdefault("wildlands_story_v2", {}),
        "cm_tier": _cm_tier,
        "cp_favourites": _cp_favourites,
        "ticket_panel_view": globals().get("TicketPanelView"),
        "ticket_control_view": globals().get("TicketControls"),
        "ticket_transcript": globals().get("_ticket_transcript"),
        "ticket_role_has": globals().get("cinnamon_role_has"),
    }


@tasks.loop(minutes=5)
async def periodic_save():
    """XP changes on every eligible message, so we batch-save it (and anything
    else pending) every few minutes instead of hitting the store on every
    single message — everything admin-triggered (warn, welcome config, etc.)
    still saves immediately when it happens."""
    await bd_save_data()


def next_case(guild_id: int) -> int:
    """Issue the next sequential moderation case number for this guild
    (warn/kick/ban/unban/mute/tempban/automod all share one counter, so mods
    can reference "case #N" unambiguously). Caller is responsible for saving —
    it's always called right before a send_log/bd_save_data anyway."""
    case_counters[guild_id] = case_counters.get(guild_id, 0) + 1
    return case_counters[guild_id]


async def storage_status() -> dict:
    """Read-only diagnostics for the ACTUAL snapshot backend and action gate.

    A successful Redis PING does not prove a saved snapshot was loaded, and a
    writable local JSON file is not safe on Render's ephemeral free filesystem.
    Never include environment values, response bodies, or exception URLs in
    command output.
    """
    store = bd_store
    using_upstash = isinstance(store.backend, _BDUpstashBackend)
    has_url = bool(BD_UPSTASH_URL and str(BD_UPSTASH_URL).strip())
    has_token = bool(BD_UPSTASH_TOKEN and str(BD_UPSTASH_TOKEN).strip())
    if has_url and has_token:
        configuration = "Both configured"
    elif has_url:
        configuration = "REST token missing"
    elif has_token:
        configuration = "REST URL missing"
    else:
        configuration = "Not configured"

    backend_name = "Upstash Redis" if using_upstash else "Local JSON file"
    connected = False
    if using_upstash:
        if has_url and has_token:
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        BD_UPSTASH_URL, json=["PING"],
                        headers={"Authorization": f"Bearer {BD_UPSTASH_TOKEN}"},
                        timeout=aiohttp.ClientTimeout(total=5),
                    ) as response:
                        # Never display the raw response, which might contain
                        # a provider message or unexpected private data.
                        if response.status == 200:
                            payload = await response.json()
                            connected = (isinstance(payload, dict)
                                         and payload.get("result") == "PONG")
            except (aiohttp.ClientError, asyncio.TimeoutError,
                    ValueError, TypeError, OSError):
                connected = False
    else:
        # Read-only path check: do not create or modify a snapshot merely
        # because an administrator requested health diagnostics.
        path = os.path.abspath(BD_DATA_FILE)
        check = path if os.path.exists(path) else (os.path.dirname(path) or ".")
        connected = bool(os.access(check, os.W_OK))

    snapshot_ready = bool(store.ready)
    status = str(store.status or "unknown")[:40]
    pending = bool(store.pending_receipt)
    allow_local = (
        os.environ.get("CINNAMON_ALLOW_LOCAL_ACTIONS", "").strip().lower()
        == "true"
    )
    # Same storage requirements as the actual conversational Catnip guard,
    # plus readiness of the currently configured backend and no pending write.
    transactions_ready = bool(
        connected and snapshot_ready and status == "ready" and not pending
        and (store.durable or allow_local)
    )

    if using_upstash and not (has_url and has_token):
        detail = (
            "Upstash is selected, but one REST setting is missing. "
            "Add both UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN "
            "in the bot service environment, then redeploy."
        )
    elif not using_upstash:
        detail = (
            "Cinnamon is using a local JSON file. "
            "It is not reliably persistent on Render Free, so confirmed "
            "Catnip actions remain blocked. Configure both Upstash REST "
            "variables and migrate existing data before switching stores."
        ) if connected else (
            "The local snapshot path is not writable. "
            "Check the filesystem and configured BOT_DATA_FILE."
        )
    elif not connected:
        detail = (
            "Upstash REST PING failed. Verify the bot service's URL, standard "
            "write-capable token, and network access; never share these values."
        )
    elif not snapshot_ready:
        detail = (
            "Upstash responds, but Cinnamon's saved snapshot is not ready "
            "or failed validation. Check private startup logs; do not reset data."
        )
    elif pending or status == "uncertain":
        detail = (
            "A storage write needs reconciliation. Avoid repeating Catnip "
            "transactions until the store is healthy."
        )
    elif status == "conflict":
        detail = (
            "A concurrent writer or stale snapshot blocked writes. "
            "Check that only one bot process is saving Cinnamon data."
        )
    else:
        detail = (
            "Upstash is reachable and the snapshot is loaded. "
            "Confirmed Catnip changes can be attempted safely."
        )

    return {
        "backend": backend_name,
        "connected": connected,  # Local means path appears writable, NOT durable.
        "detail": detail,
        "upstash_configuration": configuration,
        "durable": bool(store.durable),
        "snapshot_ready": snapshot_ready,
        "snapshot_status": status,
        "pending_transaction": pending,
        "transactions_ready": transactions_ready,
        "local_override": allow_local,
    }
# Register the OAuth-backed dashboard routes on the same Flask server that
# Render exposes. Previously dashboard.py defined a Blueprint but it was never
# mounted, so /dashboard returned the keep-alive response/404 instead of login.
import dashboard as _cinnamon_dashboard_module
_cinnamon_dashboard_module.configure_dashboard(bot, lambda: globals())
flask_app.register_blueprint(_cinnamon_dashboard_module.dashboard_bp)
