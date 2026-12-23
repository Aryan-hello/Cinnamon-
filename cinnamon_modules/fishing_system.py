"""Unified Cinnamon fishing system.

One /fish command owns the fishing UI, encounter lifecycle, journal, inventory,
rod/bait selection, chest storage and fishing statistics. Legacy Adventure saves
are migrated in place; no separate fishing database is introduced.
"""
import asyncio as _fish_asyncio
import copy as _fish_copy
import random as _fish_random
import time as _fish_time

_FISH_RARITIES = ("Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythical")
_FISH_RARITY_WEIGHTS = (54.0, 25.0, 12.0, 6.0, 2.5, 0.5)
_FISH_WEIGHT_RANGES = {
    "Common": (0.20, 2.50), "Uncommon": (0.50, 5.00),
    "Rare": (1.00, 12.00), "Epic": (3.00, 25.00),
    "Legendary": (8.00, 60.00), "Mythical": (20.00, 180.00),
}
_FISH_SELL_VALUES = {
    "Common": 100, "Uncommon": 250, "Rare": 600,
    "Epic": 1500, "Legendary": 5000, "Mythical": 15000,
}
_FISH_NAMES_BY_RARITY = {
    "Common": ("Moss Minnow", "Sand Darter", "Stone Loach", "Mist Guppy", "Frost Smelt", "Relic Minnow"),
    "Uncommon": ("Fern Perch", "Coral Carp", "Mountain Sprat", "Lunar Eel", "Snowtail Trout", "Mosaic Bream"),
    "Rare": ("Willow Trout", "Pearl Snapper", "Silverfin Pike", "Glowfin Tetra", "Iceglass Char", "Ancient Gar"),
    "Epic": ("Bramble Koi", "Tidecrest Ray", "Cliffscale Bass", "Marsh Phantom", "Glacier Koi", "Runeshell Catfish"),
    "Legendary": ("Aurora Salmon", "Crown Tuna", "Sunspire Sturgeon", "Starlight Jellyfish", "Winterking Salmon", "Golden Ruins Arowana"),
    "Mythical": ("Forest Spirit Koi", "Celestial Whale", "Abyssal Dragonfish", "Moonveil Leviathan", "Polar Phoenixfish", "Cinnamon's Golden Fish"),
}

def _fish_slug(name):
    return "_".join("".join(ch.lower() if ch.isalnum() else " " for ch in name).split())

_FISH_CATALOG = {}
for _rarity in _FISH_RARITIES:
    for _name in _FISH_NAMES_BY_RARITY[_rarity]:
        _key = _fish_slug(_name)
        _FISH_CATALOG[_key] = {
            "id": _key, "name": _name, "rarity": _rarity,
            "value": _FISH_SELL_VALUES[_rarity],
            "weight_range": _FISH_WEIGHT_RANGES[_rarity],
        }

# Six approved baits. Shop access and chest/quest sources are kept separate so
# chest-only bait cannot accidentally be purchased from the merchant.
_FISH_BAITS = {
    "normal": {"name": "Normal Bait", "price": 10, "enabled": True, "shop": True,
        "sources": ("Fishing Merchant",),
        "fish": ("Moss Minnow", "Sand Darter", "Stone Loach", "Fern Perch", "Willow Trout", "Relic Minnow", "Ancient Gar")},
    "glow": {"name": "Glowworm Bait", "price": 250, "enabled": True, "shop": True,
        "sources": ("Fishing Merchant", "Rare Chests"),
        "fish": ("Mist Guppy", "Lunar Eel", "Glowfin Tetra", "Bramble Koi", "Aurora Salmon", "Forest Spirit Koi", "Marsh Phantom", "Starlight Jellyfish", "Moonveil Leviathan")},
    "tide": {"name": "Tide Pearl Bait", "price": 200, "enabled": True, "shop": True,
        "sources": ("Fishing Merchant",),
        "fish": ("Coral Carp", "Pearl Snapper", "Tidecrest Ray", "Crown Tuna", "Celestial Whale", "Snowtail Trout")},
    "moon": {"name": "Moonblossom Bait", "price": 300, "enabled": True, "shop": False,
        "sources": ("Legendary Chests", "Special Quests"),
        "fish": ("Relic Minnow", "Mosaic Bream", "Runeshell Catfish", "Cinnamon's Golden Fish", "Golden Ruins Arowana", "Moonveil Leviathan", "Polar Phoenixfish")},
    "frostpetal": {"name": "Frostpetal Bait", "price": 225, "enabled": True, "shop": False,
        "sources": ("Rare Chests", "Epic Chests"),
        "fish": ("Frost Smelt", "Snowtail Trout", "Iceglass Char", "Glacier Koi", "Winterking Salmon", "Polar Phoenixfish", "Crown Tuna")},
    "emberglow": {"name": "Emberglow Bait", "price": 225, "enabled": True, "shop": False,
        "sources": ("Rare Chests", "Epic Chests"),
        "fish": ("Mountain Sprat", "Silverfin Pike", "Cliffscale Bass", "Sunspire Sturgeon", "Abyssal Dragonfish", "Ancient Gar", "Golden Ruins Arowana")},
}
_FISH_BAIT_BY_NAME = {
    name: bait_id for bait_id, bait in _FISH_BAITS.items()
    for name in bait["fish"]
}
_FISH_RODS = {
    "woodland": {"name": "Woodland Rod", "price": 0, "kind": "starter", "catch_control": 0.00, "discovery": 0.00},
    "silverstream": {"name": "Silverstream Rod", "price": 1250, "kind": "shop", "catch_control": 0.04, "discovery": 0.02},
    "starlit": {"name": "Starlit Rod", "price": 5500, "kind": "shop", "catch_control": 0.08, "discovery": 0.04},
    "ironbark": {"name": "Ironbark Rod", "price": None, "kind": "craft", "catch_control": 0.11, "discovery": 0.06},
    "crystalweave": {"name": "Crystalweave Rod", "price": None, "kind": "craft", "catch_control": 0.14, "discovery": 0.08},
    "frostbound": {"name": "Frostbound Rod", "price": None, "kind": "craft", "catch_control": 0.17, "discovery": 0.10},
    "sunforge": {"name": "Sunforge Rod", "price": None, "kind": "craft", "catch_control": 0.19, "discovery": 0.12},
    "celestial": {"name": "Celestial Rod", "price": None, "kind": "craft", "catch_control": 0.20, "discovery": 0.15},
    "treasure": {"name": "Treasure Fishing Rod", "price": None, "kind": "treasure", "catch_control": 0.00, "discovery": 0.00},
}

# Shared inventory contract: future Mining grants these same material IDs.
_FISH_MATERIALS = {
    "enchanted_wood": "Enchanted Wood", "ancient_wood": "Ancient Wood",
    "celestial_wood": "Celestial Wood", "verdant_crystal": "Verdant Crystal",
    "azure_crystal": "Azure Crystal", "frost_crystal": "Frost Crystal",
    "ember_crystal": "Ember Crystal", "void_crystal": "Void Crystal",
    "reinforced_thread": "Reinforced Thread", "enchanted_thread": "Enchanted Thread",
    "celestial_thread": "Celestial Thread",
}
_FISH_ROD_RECIPES = {
    "ironbark": {"requires": "starlit", "cost": {"enchanted_wood": 5, "verdant_crystal": 3, "reinforced_thread": 5}},
    "crystalweave": {"requires": "ironbark", "cost": {"ancient_wood": 8, "azure_crystal": 8, "enchanted_thread": 8}},
    "frostbound": {"requires": "crystalweave", "cost": {"ancient_wood": 12, "frost_crystal": 12, "enchanted_thread": 10}},
    "sunforge": {"requires": "frostbound", "cost": {"ancient_wood": 16, "ember_crystal": 18, "enchanted_thread": 15}},
    "celestial": {"requires": "sunforge", "cost": {"celestial_wood": 25, "void_crystal": 25, "celestial_thread": 20}},
}
_FISH_THREAD_RECIPES = {
    "enchanted_thread": {"output": "enchanted_thread", "amount": 1, "cost": {"reinforced_thread": 3, "verdant_crystal": 2}},
    "celestial_thread": {"output": "celestial_thread", "amount": 1, "cost": {"enchanted_thread": 3, "void_crystal": 3}},
}
# Provisional chest material odds; these remain playtest settings.
_FISH_CHEST_REWARD_WEIGHTS = (56, 25, 11, 6, 2)
_FISH_CHEST_MATERIAL_DROPS = {
    "common": ("enchanted_wood",), "rare": ("ancient_wood",),
    "epic": ("ancient_wood", "celestial_wood"),
    "legendary": ("ancient_wood", "celestial_wood"),
}

_FISH_SEAGRASS_COMPATIBLE_PETS = ("Parrot", "Otter", "Penguin", "Snow Leopard", "Kraken")
_FISH_SEAGRASS_PET_XP = 10  # Matches the existing +10 XP awarded for a completed work session.

def _fish_feed_active_pet(guild_id, user_id, player):
    """Feed one Sea Grass to an active fishing-compatible pet for +10 pet XP."""
    if int(player.get("sea_grass", 0)) < 1:
        return False, "no_sea_grass", {}
    ability_fn = globals().get("_collectible_pet_ability")
    if not callable(ability_fn):
        return False, "pet_system_unavailable", {}
    info = ability_fn(guild_id, user_id) or {}
    pet = info.get("pet")
    species = info.get("species")
    if not isinstance(pet, dict):
        return False, "no_active_pet", {}
    if species not in _FISH_SEAGRASS_COMPATIBLE_PETS:
        return False, "incompatible_pet", {"species": species}
    pet["xp"] = max(0, int(pet.get("xp", 0))) + _FISH_SEAGRASS_PET_XP
    level_fn = globals().get("_collectible_pet_level")
    if callable(level_fn):
        pet["level"] = level_fn(pet["xp"])
    player["sea_grass"] = int(player.get("sea_grass", 0)) - 1
    return True, "fed", {"species": species, "level": int(pet.get("level", 1)), "pet": pet}

def _fish_craft_recipe(player, recipe_id):
    """Apply a deterministic recipe; caller handles persistence and rollback."""
    player.setdefault("materials", {})
    materials = player["materials"]
    rods = player.setdefault("rods", ["woodland"])
    if recipe_id in _FISH_ROD_RECIPES:
        if recipe_id in rods:
            return False, "already_owned", {}
        recipe = _FISH_ROD_RECIPES[recipe_id]
        if recipe["requires"] not in rods:
            return False, "missing_previous_rod", {"rod": recipe["requires"]}
        cost = recipe["cost"]
    elif recipe_id in _FISH_THREAD_RECIPES:
        recipe = _FISH_THREAD_RECIPES[recipe_id]
        cost = recipe["cost"]
    else:
        return False, "unknown_recipe", {}
    missing = {key: amount - max(0, int(materials.get(key, 0)))
               for key, amount in cost.items()
               if max(0, int(materials.get(key, 0))) < amount}
    if missing:
        return False, "missing_materials", missing
    for key, amount in cost.items():
        materials[key] = int(materials.get(key, 0)) - amount
        if materials[key] <= 0:
            materials.pop(key, None)
    if recipe_id in _FISH_ROD_RECIPES:
        rods.append(recipe_id)
        return True, "rod_crafted", {}
    output = recipe["output"]
    materials[output] = int(materials.get(output, 0)) + int(recipe["amount"])
    return True, "thread_crafted", {}

# Playtest starting weights only. These are configuration defaults, not final
# economy approvals. The user can tune them before release.
_FISH_REWARD_WEIGHTS = {"fish": 97.5, "sea_grass": 2.25, "treasure_chest": 0.25}
_FISH_CHEST_TIERS = {
    "common": {"label": "Common", "emoji": "🟫", "weight": 72, "catnip": (100, 250), "bait": "normal"},
    "rare": {"label": "Rare", "emoji": "🟦", "weight": 20, "catnip": (250, 600), "bait": "glow"},
    "epic": {"label": "Epic", "emoji": "🟪", "weight": 7, "catnip": (600, 1200), "bait": "tide"},
    "legendary": {"label": "Legendary", "emoji": "🟨", "weight": 1, "catnip": (1200, 2500), "bait": "moon"},
}
_FISH_CHEST_COLLECTIBLES = {
    "common": "Old Coin", "rare": "Pearl Fragment",
    "epic": "Ancient Scale", "legendary": "Abyssal Pearl",
}
_FISH_ACTIONS = ("reel", "hold", "ease")
_FISH_BEHAVIOURS = (
    ("pulling hard", "ease"),
    ("getting tired", "reel"),
    ("moving sideways", "hold"),
)
_FISH_HOOK_SECONDS = 5
_FISH_TURN_SECONDS = 8
_FISH_BITE_MIN_SECONDS = 6
_FISH_BITE_MAX_SECONDS = 13
# Share economy transaction locks across fishing and shop inventory operations.
_FISH_LOCKS = _CINNAMON_SHOP_LOCKS
_WLF_PURCHASE_LOCKS = {}  # Compatibility lock used by the Adventure story.
_FISH_LEGACY_AREAS = (
    "whispering_woods", "quiet_shore", "stoneback_highlands",
    "moonlit_marsh", "frostfall_pass", "forgotten_ruins",
)
_FISH_LEGACY_AREA_LABELS = (
    "Whispering Woods", "Quiet Shore", "Stoneback Highlands",
    "Moonlit Marsh", "Frostfall Pass", "Forgotten Ruins",
)

def _fish_root():
    return advanced_features_data.setdefault("wildlands_fishing_v1", {})

def _fish_server(guild_id):
    server = _fish_root().setdefault(str(int(guild_id)), {})
    server.pop("merchants", None)
    server.pop("merchant_windows", None)
    server.setdefault("members", {})
    return server

def _fish_legacy_key_map():
    mapping = {}
    for area_index, area in enumerate(_FISH_LEGACY_AREAS):
        for rarity_index, rarity in enumerate(_FISH_RARITIES):
            name = _FISH_NAMES_BY_RARITY[rarity][area_index]
            mapping[f"{area}:{rarity_index}"] = _fish_slug(name)
    return mapping

_FISH_LEGACY_KEYS = _fish_legacy_key_map()

def _fish_migrate_player(player):
    """Convert old region-keyed fish records into the universal 36-fish catalog."""
    if not isinstance(player, dict) or int(player.get("fishing_schema", 0) or 0) >= 2:
        return player
    def canonical(key):
        raw = str(key)
        if raw in _FISH_CATALOG:
            return raw
        if raw in _FISH_LEGACY_KEYS:
            return _FISH_LEGACY_KEYS[raw]
        return raw
    old_fish = player.get("fish", {})
    if not isinstance(old_fish, dict):
        old_fish = {}
    migrated_fish = {}
    if isinstance(old_fish, dict):
        for key, count in old_fish.items():
            new_key = canonical(key)
            if new_key not in _FISH_CATALOG:
                continue
            try:
                migrated_fish[new_key] = migrated_fish.get(new_key, 0) + max(0, int(count))
            except (TypeError, ValueError):
                continue
    player["fish"] = migrated_fish
    old_seen = player.get("seen", [])
    if not isinstance(old_seen, list):
        old_seen = []
    player["seen"] = list(dict.fromkeys(
        canonical(key) for key in old_seen if canonical(key) in _FISH_CATALOG
    ))
    book = player.setdefault("collection_book", {})
    if not isinstance(book, dict):
        book = {}
        player["collection_book"] = book
    species = book.setdefault("species", {})
    if not isinstance(species, dict):
        species = {}
        book["species"] = species
    migrated_species = {}
    for key, record in list(species.items()):
        new_key = canonical(key)
        if new_key not in _FISH_CATALOG or not isinstance(record, dict):
            continue
        if new_key not in migrated_species:
            migrated_species[new_key] = _fish_copy.deepcopy(record)
        else:
            current = migrated_species[new_key]
            current["catches"] = max(0, int(current.get("catches", 0))) + max(0, int(record.get("catches", 0)))
            old_big = record.get("biggest_kg")
            if old_big is not None and (current.get("biggest_kg") is None or float(old_big) > float(current["biggest_kg"])):
                current["biggest_kg"] = old_big
    book["species"] = migrated_species
    species = migrated_species
    # Seed legacy discoveries without inventing dates or catches beyond saved inventory.
    for key in player["seen"]:
        owned_count = max(0, int(migrated_fish.get(key, 0)))
        species.setdefault(key, {
            "first_discovered_at": None,
            "first_discovery_known": False,
            "catches": owned_count,
            "biggest_kg": None,
            "biggest_at": None,
        })
    book.setdefault("total_catches", sum(
        max(0, int(record.get("catches", 0)))
        for record in migrated_species.values() if isinstance(record, dict)
    ))
    for record_name in ("biggest_catch", "rarest_catch"):
        record = book.get(record_name)
        if isinstance(record, dict) and record.get("fish_key"):
            record["fish_key"] = canonical(record["fish_key"])
    book.pop("regional_milestones", None)
    book.setdefault("milestones_claimed", [])
    book.setdefault("badges", [])
    player["rod"] = {"twig": "woodland", "silver": "silverstream"}.get(player.get("rod"), player.get("rod", "woodland"))
    old_rods = player.get("rods", ["woodland"])
    if not isinstance(old_rods, list):
        old_rods = ["woodland"]
    player["rods"] = list(dict.fromkeys(
        {"twig": "woodland", "silver": "silverstream"}.get(r, r)
        for r in old_rods
        if {"twig": "woodland", "silver": "silverstream"}.get(r, r) in _FISH_RODS
    ))
    if "woodland" not in player["rods"]:
        player["rods"].insert(0, "woodland")
    if player["rod"] not in player["rods"]:
        player["rod"] = "woodland"
    player.setdefault("bait", {"normal": 10})
    player.setdefault("treasure_chests", {})
    player.setdefault("treasure_items", {})
    player.setdefault("materials", {})
    player.setdefault("sea_grass", 0)
    player.setdefault("fishing_stats", {
        "attempts": 0, "catches": 0, "escapes": 0, "treasure_chests": 0,
        "sea_grass": 0, "fish_sold": 0, "catnip_earned": 0, "total_weight_kg": 0.0,
    })
    old_session = player.get("fishing_session")
    if old_session:
        # Discord ephemeral views cannot survive a process restart. The cast was
        # already valid, so the consumed bait is not refunded during migration.
        player["fishing_session"] = None
    player.setdefault("fishing_session", None)
    player["location"] = "the_fishing_grounds"
    player.pop("area", None)
    player.pop("next_gather", None)
    player.pop("next_cast", None)
    player.pop("rod_broken", None)
    player.setdefault("selected_bait", "normal")
    player["fishing_schema"] = 2
    return player

def _wlf_player(guild_id, user_id):
    player = _fish_server(guild_id)["members"].setdefault(str(int(user_id)), {})
    _fish_migrate_player(player)
    player.setdefault("areas", [])  # Historical Adventure-story metadata only; never used as fishing locations.
    player.setdefault("bait", {"normal": 10})
    player.setdefault("selected_bait", "normal")
    player.setdefault("fish", {})
    player.setdefault("seen", [])
    player.setdefault("rods", ["woodland"])
    player.setdefault("rod", "woodland")
    player.setdefault("sea_grass", 0)
    player.setdefault("treasure_chests", {})
    player.setdefault("treasure_items", {})
    player.setdefault("materials", {})
    player.setdefault("fishing_stats", {})
    player.setdefault("fishing_session", None)
    player.setdefault("location", "the_fishing_grounds")
    return player

def _wlf_area(area_id):
    """Compatibility for old story prose; these labels are not fishing locations."""
    try:
        index = _FISH_LEGACY_AREAS.index(str(area_id))
        return (str(area_id), _FISH_LEGACY_AREA_LABELS[index], "", None)
    except ValueError:
        return ("the_fishing_grounds", "The Fishing Grounds", "", None)

async def _wlf_award_story_access(interaction, kind="bait", guild_id=None):
    return "\n🎣 Fishing is now available to everyone through the single /fish interface."

async def _wlf_attempt_merchant(guild, *, finder=None, announce_channel=None, chance=0.12):
    return ""

def _fish_eligible(bait_id):
    bait = _FISH_BAITS.get(str(bait_id))
    if not bait:
        return []
    allowed = set(bait["fish"])
    return [key for key, fish in _FISH_CATALOG.items() if fish["name"] in allowed]

def _fish_roll_target(bait_id, discovery_bonus=0.0, *, treasure_rod=False):
    """Choose an eligible fish; rarity weights are renormalised to the bait pool."""
    eligible = _fish_eligible(bait_id)
    if not eligible:
        return None
    weights = []
    rarities = []
    for rarity, base in zip(_FISH_RARITIES, _FISH_RARITY_WEIGHTS):
        if any(_FISH_CATALOG[key]["rarity"] == rarity for key in eligible):
            rarities.append(rarity)
            weights.append(base)
    bonus = max(0.0, min(0.15, float(discovery_bonus or 0.0)))
    if weights and bonus:
        # Discovery is a relative rarity-selection modifier, not percentage points.
        weights[0] = max(0.01, weights[0] * (1.0 - bonus))
        for index in range(1, len(weights)):
            weights[index] *= 1.0 + bonus
    if treasure_rod and "Mythical" in rarities:
        weights[rarities.index("Mythical")] *= 2.0
    rarity = _fish_random.choices(rarities, weights=weights, k=1)[0]
    pool = [key for key in eligible if _FISH_CATALOG[key]["rarity"] == rarity]
    return _fish_random.choice(pool)

def _fish_roll_reward_category(pet=None, rod=None):
    weights = dict(_FISH_REWARD_WEIGHTS)
    if pet and pet.get("ability") == "treasure_hunter":
        bonus = max(0.0, float(pet.get("value", 0.0)) * 100.0)
        weights["treasure_chest"] += bonus
        weights["fish"] = max(0.0, weights["fish"] - bonus)
    # Treasure Rod: +25% relative chest weighting stacks with the explicit 2x
    # chest weighting, yielding 2.5x normal chest weight before normalization.
    if rod == "treasure":
        weights["treasure_chest"] *= 2.5
    return _fish_random.choices(tuple(weights), weights=tuple(weights.values()), k=1)[0]

def _fish_new_session(guild_id, user_id, bait_id):
    player = _wlf_player(guild_id, user_id)
    if not _fish_eligible(bait_id):
        raise ValueError("That bait cannot attract any fish.")
    if int(player.get("bait", {}).get(bait_id, 0)) < 1:
        raise ValueError("You do not have that bait.")
    pet_fn = globals().get("_collectible_pet_ability")
    pet = pet_fn(guild_id, user_id) if callable(pet_fn) else {}
    rod_id = player.get("rod", "woodland")
    rod = _FISH_RODS.get(rod_id, _FISH_RODS["woodland"])
    category = _fish_roll_reward_category(pet, rod=rod_id)
    target = _fish_roll_target(
        bait_id,
        rod.get("discovery", 0.0) + (pet.get("value", 0.0) if pet.get("ability") == "rare_fish" else 0.0),
        treasure_rod=(rod_id == "treasure"),
    ) if category == "fish" else None
    rarity = _FISH_CATALOG[target]["rarity"] if target else ("Epic" if category == "treasure_chest" else "Common")
    difficulty = {"Common": 2, "Uncommon": 3, "Rare": 4, "Epic": 5, "Legendary": 6, "Mythical": 7}
    return {
        "id": f"{guild_id}-{user_id}-{_fish_time.time_ns()}",
        "phase": "waiting", "started_at": _fish_time.time(),
        "bait": bait_id, "category": category, "fish_key": target,
        "rarity": rarity, "stamina": difficulty[rarity] * 10,
        "max_stamina": difficulty[rarity] * 10, "tension": 45,
        "turn": 0, "behaviour": None,
    }

def _fish_action_is_current(session, expected_turn):
    """Reject duplicate button clicks and callbacks from an earlier fight turn."""
    if not isinstance(session, dict) or session.get("phase") != "fight":
        return False
    try:
        return int(session.get("turn", 0)) == int(expected_turn)
    except (TypeError, ValueError):
        return False

def _fish_apply_action(session, action, *, catch_control=0.0):
    """Apply one clue/action pair. Returns whether the action was correct."""
    behaviour = session.get("behaviour")
    expected = next((right for clue, right in _FISH_BEHAVIOURS if clue == behaviour), None)
    correct = action == expected
    control = max(0.0, min(0.20, float(catch_control or 0.0)))
    if correct:
        stamina_loss = {"reel": 20, "hold": 12, "ease": 10}[action]
        tension_change = {"reel": 10, "hold": -7, "ease": -18}[action]
        session["stamina"] -= stamina_loss
        session["tension"] += tension_change
    else:
        session["stamina"] = min(session["max_stamina"], session["stamina"] + 3)
        session["tension"] += 20 * (1.0 - control)
    session["tension"] = max(0, min(100, int(round(session["tension"]))))
    session["turn"] = int(session.get("turn", 0)) + 1
    return correct

def _fish_record_catch(player, fish_key, *, bait, rod):
    fish = _FISH_CATALOG[fish_key]
    low, high = fish["weight_range"]
    weight = round(_fish_random.uniform(low, high), 2)
    owned = player.setdefault("fish", {})
    owned[fish_key] = int(owned.get(fish_key, 0)) + 1
    seen = player.setdefault("seen", [])
    is_new = fish_key not in seen
    if is_new:
        seen.append(fish_key)
    book = player.setdefault("collection_book", {})
    species = book.setdefault("species", {})
    record = species.setdefault(fish_key, {
        "first_discovered_at": int(_fish_time.time()) if is_new else None,
        "first_discovery_known": bool(is_new), "catches": 0,
        "biggest_kg": None, "biggest_at": None,
    })
    record["catches"] = int(record.get("catches", 0)) + 1
    if record.get("biggest_kg") is None or weight > float(record["biggest_kg"]):
        record["biggest_kg"] = weight
        record["biggest_at"] = int(_fish_time.time())
    book["total_catches"] = int(book.get("total_catches", 0)) + 1
    book.setdefault("badges", [])
    book.setdefault("milestones_claimed", [])
    milestones = []
    for threshold, badge, title in (
        (1, "First Cast", "First Catcher"), (6, "Local Regular", "Local Legend"),
        (12, "Waters Wanderer", "Waters Wanderer"), (18, "Deepwater Hunter", "Deepwater Hunter"),
        (24, "Rarity Seeker", "Rarity Seeker"), (30, "Master Angler", "Master Angler"),
        (36, "The Complete Angler", "The Complete Angler"),
    ):
        marker = f"species_{threshold}"
        if len(seen) >= threshold and marker not in book["milestones_claimed"]:
            book["milestones_claimed"].append(marker)
            if badge not in book["badges"]:
                book["badges"].append(badge)
            player.setdefault("collection_titles", [])
            if title not in player["collection_titles"]:
                player["collection_titles"].append(title)
            milestones.append(title)
    biggest = book.get("biggest_catch")
    if biggest is None or weight > float(biggest.get("weight_kg", 0)):
        book["biggest_catch"] = {"fish_key": fish_key, "weight_kg": weight, "caught_at": int(_fish_time.time()), "bait": bait, "rod": rod}
    rarity_rank = _FISH_RARITIES.index(fish["rarity"])
    rarest = book.get("rarest_catch")
    old_rank = (_FISH_RARITIES.index(_FISH_CATALOG[rarest["fish_key"]]["rarity"])
                if rarest and rarest.get("fish_key") in _FISH_CATALOG else -1)
    if rarest is None or rarity_rank > old_rank:
        book["rarest_catch"] = {"fish_key": fish_key, "weight_kg": weight, "caught_at": int(_fish_time.time()), "bait": bait, "rod": rod}
    stats = player.setdefault("fishing_stats", {})
    stats["total_weight_kg"] = round(float(stats.get("total_weight_kg", 0.0)) + weight, 2)
    return {"weight": weight, "new": is_new, "milestones": milestones}

def _fish_finish_reward(guild_id, user_id, player, session):
    category = session["category"]
    stats = player.setdefault("fishing_stats", {})
    stats["catches"] = int(stats.get("catches", 0)) + 1
    if category == "fish":
        fish_key = session["fish_key"]
        pet_fn = globals().get("_collectible_pet_ability")
        pet = pet_fn(guild_id, user_id) if callable(pet_fn) else {}
        count = 1
        if pet.get("ability") == "penguin" and _fish_random.random() < float(pet.get("value", 0.0)):
            count = 2
        # Record the first catch and any extra copy separately so weight records
        # reflect actual specimens rather than a single shared weight.
        result = _fish_record_catch(player, fish_key, bait=session["bait"], rod=player.get("rod", "woodland"))
        if count == 2:
            extra = _fish_record_catch(player, fish_key, bait=session["bait"], rod=player.get("rod", "woodland"))
            result["weight"] = max(result["weight"], extra["weight"])
        return {"category": "fish", "fish": _FISH_CATALOG[fish_key], "count": count, **result}
    if category == "sea_grass":
        amount = _fish_random.randint(1, 2)
        player["sea_grass"] = int(player.get("sea_grass", 0)) + amount
        stats["sea_grass"] = int(stats.get("sea_grass", 0)) + amount
        return {"category": "sea_grass", "amount": amount}
    tier = _fish_random.choices(tuple(_FISH_CHEST_TIERS), weights=[_FISH_CHEST_TIERS[k]["weight"] for k in _FISH_CHEST_TIERS], k=1)[0]
    chests = player.setdefault("treasure_chests", {})
    chests[tier] = int(chests.get(tier, 0)) + 1
    stats["treasure_chests"] = int(stats.get("treasure_chests", 0)) + 1
    return {"category": "treasure_chest", "tier": tier, "chest": _FISH_CHEST_TIERS[tier]}

def _fish_embed(title, description, *, footer="The Fishing Grounds"):
    embed = discord.Embed(title=str(title)[:256], description=str(description)[:3900], color=0xD89138)
    embed.set_author(name="🐈 CINNAMON · THE FISHING GROUNDS")
    embed.set_footer(text=footer)
    return embed

class _FishView(discord.ui.View):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=240)
        self.guild_id, self.user_id = int(guild_id), int(user_id)
        self.page = "home"
        self.page_index = 0
        self.selected = None
        self.selected_fish = None
        self.phase = "menu"
        self.message = None
        self.session_id = None
        self.configure()

    def player(self):
        return _wlf_player(self.guild_id, self.user_id)

    def lock(self):
        return _FISH_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())

    async def interaction_check(self, interaction):
        if not interaction.guild or interaction.guild.id != self.guild_id or interaction.user.id != self.user_id:
            await interaction.response.send_message("🐈 This fishing interface belongs to another angler.", ephemeral=True)
            return False
        return True

    def configure(self):
        self.clear_items()
        if self.phase == "menu":
            if self.page == "home":
                options = [
                    ("start", "Start Fishing", "Cast your line and play the fishing minigame"),
                    ("rod", "Select Rod", "Equip or browse fishing rods"),
                    ("bait", "Select Bait", "Choose bait and buy available bait"),
                    ("journal", "Fishing Journal", "Track all 36 fish"),
                    ("inventory", "Inventory", "Fish, bait, Sea Grass and treasure"),
                    ("crafting", "Crafting", "Rod and thread crafting"),
                    ("stats", "Fishing Stats", "Your fishing records"),
                    ("chests", "Treasure Chests", "View and open collected chests"),
                ]
                self.add_item(discord.ui.Select(
                    placeholder="Choose a Fishing Grounds activity",
                    options=[discord.SelectOption(label=label, value=value, description=desc) for value, label, desc in options],
                    row=0))
                self.children[-1].callback = self.navigate
            elif self.page == "rod":
                options = [discord.SelectOption(label=cfg["name"], value=key,
                    description=("Owned" if key in self.player().get("rods", []) else
                                 f"{cfg['price']:,} Catnip" if cfg["price"] is not None else "Crafting / treasure unlock")) 
                    for key, cfg in _FISH_RODS.items()]
                select = discord.ui.Select(placeholder="Choose a rod", options=options[:25], row=0)
                select.callback = self.choose_rod
                self.add_item(select)
                self.add_item(discord.ui.Button(label="Equip / Buy", style=discord.ButtonStyle.success, custom_id="fish:rod:confirm", row=1))
                self.children[-1].callback = self.confirm_rod
            elif self.page == "bait":
                options = [discord.SelectOption(label=cfg["name"], value=key,
                    description=(f"Owned: {int(self.player().get('bait', {}).get(key, 0))} · {', '.join(cfg.get('sources', ())) }" if cfg["enabled"] else "Unavailable"))
                    for key, cfg in _FISH_BAITS.items()]
                select = discord.ui.Select(placeholder="Choose bait", options=options, row=0)
                select.callback = self.choose_bait
                self.add_item(select)
                equip = discord.ui.Button(label="Equip Selected", style=discord.ButtonStyle.primary, row=1)
                equip.callback = self.confirm_bait
                self.add_item(equip)
                buy = discord.ui.Button(label="Buy 10", style=discord.ButtonStyle.success, row=1,
                    disabled=(not _FISH_BAITS[self.selected or self.player().get("selected_bait", "normal")]["enabled"] or not _FISH_BAITS[self.selected or self.player().get("selected_bait", "normal")].get("shop", False)))
                buy.callback = self.buy_bait
                self.add_item(buy)
            elif self.page == "journal":
                start = self.page_index * 6
                self.add_item(discord.ui.Button(label="Back", style=discord.ButtonStyle.secondary, row=0))
                self.children[-1].callback = self.back_home
                self.add_item(discord.ui.Button(label="Previous", style=discord.ButtonStyle.secondary, disabled=self.page_index == 0, row=1))
                self.children[-1].callback = self.previous_page
                self.add_item(discord.ui.Button(label="Next", style=discord.ButtonStyle.primary, disabled=start + 6 >= len(_FISH_CATALOG), row=1))
                self.children[-1].callback = self.next_page
            elif self.page == "chests":
                tiers = [discord.SelectOption(label=cfg["label"], value=key,
                    description=f"Owned: {int(self.player().get('treasure_chests', {}).get(key, 0))}")
                    for key, cfg in _FISH_CHEST_TIERS.items()]
                select = discord.ui.Select(placeholder="Choose a chest to open", options=tiers, row=0)
                select.callback = self.choose_chest
                self.add_item(select)
                self.add_item(discord.ui.Button(label="Open 1 Chest", style=discord.ButtonStyle.success, row=1))
                self.children[-1].callback = self.open_chest
            else:
                self.add_item(discord.ui.Button(label="Back to Fishing Grounds", style=discord.ButtonStyle.secondary))
                self.children[-1].callback = self.back_home
                if self.page == "inventory":
                    owned = [(key, int(count)) for key, count in self.player().get("fish", {}).items()
                             if key in _FISH_CATALOG and int(count) > 0]
                    if owned:
                        start = self.page_index * 25
                        page_owned = owned[start:start + 25]
                        select = discord.ui.Select(placeholder="Choose a fish to sell",
                            options=[discord.SelectOption(label=f"{_FISH_CATALOG[key]['name']} ×{count}", value=key)
                                     for key, count in page_owned], row=1)
                        select.callback = self.choose_sale
                        self.add_item(select)
                        button = discord.ui.Button(label="Sell 1 selected fish", style=discord.ButtonStyle.success, row=2)
                        button.callback = self.sell_selected
                        self.add_item(button)
                        if len(owned) > 25:
                            previous = discord.ui.Button(label="Previous", style=discord.ButtonStyle.secondary,
                                disabled=self.page_index == 0, row=3)
                            previous.callback = self.previous_page
                            self.add_item(previous)
                            next_button = discord.ui.Button(label="Next", style=discord.ButtonStyle.primary,
                                disabled=start + 25 >= len(owned), row=3)
                            next_button.callback = self.next_page
                            self.add_item(next_button)
                if self.page == "inventory":
                    feed = discord.ui.Button(
                        label="Feed active pet · 1 Sea Grass",
                        style=discord.ButtonStyle.primary, row=2,
                        disabled=int(self.player().get("sea_grass", 0)) < 1)
                    feed.callback = self.feed_sea_grass
                    self.add_item(feed)
                if self.page == "crafting":
                    options = []
                    for key, recipe in _FISH_ROD_RECIPES.items():
                        options.append(discord.SelectOption(
                            label=_FISH_RODS[key]["name"], value="rod:" + key,
                            description="Requires " + _FISH_RODS[recipe["requires"]]["name"]))
                    for key in _FISH_THREAD_RECIPES:
                        options.append(discord.SelectOption(
                            label=_FISH_MATERIALS[key], value="thread:" + key,
                            description="Craft 1 using the listed materials"))
                    select = discord.ui.Select(placeholder="Choose a rod or thread recipe", options=options, row=1)
                    select.callback = self.choose_craft
                    self.add_item(select)
                    craft = discord.ui.Button(label="Craft selected", style=discord.ButtonStyle.success, row=2)
                    craft.callback = self.craft_selected
                    self.add_item(craft)
                    buy = discord.ui.Button(label="Buy Reinforced Thread · 200 Catnip", style=discord.ButtonStyle.primary, row=2)
                    buy.callback = self.buy_reinforced_thread
                    self.add_item(buy)
        elif self.phase == "bite":
            button = discord.ui.Button(label="HOOK!", emoji="⚡", style=discord.ButtonStyle.danger)
            button.callback = self.hook
            self.add_item(button)
        elif self.phase == "fight":
            current_turn = int((self.player().get("fishing_session") or {}).get("turn", 0))
            for label, action, emoji in (("REEL", "reel", "🎣"), ("HOLD", "hold", "✋"), ("EASE", "ease", "↘️")):
                button = discord.ui.Button(label=label, emoji=emoji, style=discord.ButtonStyle.primary)
                async def callback(interaction, chosen=action, expected_turn=current_turn):
                    await self.fight(interaction, chosen, expected_turn)
                button.callback = callback
                self.add_item(button)
        elif self.phase == "result":
            button = discord.ui.Button(label="Return to Fishing Grounds", style=discord.ButtonStyle.success)
            button.callback = self.back_home
            self.add_item(button)

    def render(self):
        player = self.player()
        if self.phase == "bite":
            return _fish_embed("❗ SOMETHING BITES!", f"Your rod jerks! Press **HOOK!** within {_FISH_HOOK_SECONDS} seconds.")
        if self.phase == "fight":
            state = player.get("fishing_session") or {}
            clue = state.get("behaviour", "moving")
            return _fish_embed("🐟 Fish on the line!",
                f"**The fish is {clue}.**\n\n"
                f"**Fish stamina:** {max(0, state.get('stamina', 0))}/{state.get('max_stamina', 0)}\n"
                f"**Line tension:** {state.get('tension', 0)}/100\n"
                f"**Turn:** {state.get('turn', 0)}\n\n"
                f"Choose the correct response: **REEL**, **HOLD**, or **EASE**.\n"
                f"You have **{_FISH_TURN_SECONDS} seconds** to react.")
        if self.phase == "result":
            return self.result_embed
        if self.page == "home":
            rod = _FISH_RODS.get(player.get("rod"), _FISH_RODS["woodland"])
            bait_id = player.get("selected_bait", "normal")
            bait = _FISH_BAITS.get(bait_id, _FISH_BAITS["normal"])
            discovered = len(set(player.get("seen", [])) & set(_FISH_CATALOG))
            return _fish_embed("🎣 The Fishing Grounds",
                f"**Location:** The Fishing Grounds\n"
                f"**Fishing rod:** {rod['name']}\n"
                f"**Selected bait:** {bait['name']} ×{int(player.get('bait', {}).get(bait_id, 0))}\n"
                f"**Fish discovered:** {discovered}/36\n\n"
                "Cast your line, manage your gear, browse your journal, or check your fishing records.")
        if self.page == "rod":
            rod = self.selected or player.get("rod", "woodland")
            cfg = _FISH_RODS.get(rod, _FISH_RODS["woodland"])
            owned = rod in player.get("rods", [])
            return _fish_embed("🪝 Fishing Rods",
                f"**Selected:** {cfg['name']}\n"
                f"**Status:** {'Owned' if owned else 'Available to buy' if cfg['kind'] == 'shop' else 'Crafting / treasure unlock'}\n"
                f"**Catch Control:** {cfg['catch_control'] * 100:.0f}%\n**Discovery:** {cfg['discovery'] * 100:.0f}%\n"
                + ("**Passive:** +25% relative chest weight and 2× Mythical/chest selection weight.\n\n" if rod == "treasure" else "\n")
                + "Silverstream costs 1,250 Catnip. Starlit costs 5,500 Catnip. Higher rods use the planned crafting progression.")
        if self.page == "bait":
            bait_id = self.selected or player.get("selected_bait", "normal")
            cfg = _FISH_BAITS.get(bait_id, _FISH_BAITS["normal"])
            return _fish_embed("🪱 Fishing Bait",
                f"**Selected:** {cfg['name']}\n"
                f"**Owned:** {int(player.get('bait', {}).get(bait_id, 0))}\n"
                f"**Price:** {str(cfg['price']) + ' Catnip' if cfg.get('shop') and cfg['price'] is not None else 'Not sold by merchant'}\n"
                f"**Acquisition:** {', '.join(cfg.get('sources', ())) }\n"
                f"**Eligible fish:** {len(_fish_eligible(bait_id))}\n\n"
                "Choose a bait you own to equip it.")
        if self.page == "journal":
            start = self.page_index * 6
            rows = []
            book = player.get("collection_book", {})
            discovered = len(set(player.get("seen", [])) & set(_FISH_CATALOG))
            biggest = book.get("biggest_catch") or {}
            rarest = book.get("rarest_catch") or {}
            biggest_fish = _FISH_CATALOG.get(biggest.get("fish_key"), {}).get("name")
            rarest_fish = _FISH_CATALOG.get(rarest.get("fish_key"), {}).get("name")
            biggest_label = (f"{biggest_fish} · {float(biggest.get('weight_kg', 0.0)):.2f} kg"
                             if biggest_fish else "—")
            rarest_label = (f"{rarest_fish} · {_FISH_CATALOG[rarest['fish_key']]['rarity']}"
                            if rarest_fish else "—")
            badges = book.get("badges", [])
            titles = player.get("collection_titles", [])
            summary = (
                f"**Lifetime catches:** {int(book.get('total_catches', 0))}\n"
                f"**Biggest catch:** {biggest_label}\n"
                f"**Rarest catch:** {rarest_label}\n"
                f"**Collection badges:** {', '.join(badges) if badges else 'None yet'}\n"
                f"**Unlocked titles:** {', '.join(titles) if titles else 'None yet'}"
            )
            for key, fish in list(_FISH_CATALOG.items())[start:start + 6]:
                found = key in player.get("seen", [])
                record = book.get("species", {}).get(key, {})
                line = f"{'✅' if found else '🔒'} **{fish['name']}** · {fish['rarity']}"
                if found:
                    accepted = [bait["name"] for bait in _FISH_BAITS.values() if fish["name"] in bait["fish"]]
                    line += (f" · Caught {int(record.get('catches', 0))}"
                             f" · Best {record.get('biggest_kg') or '—'} kg"
                             f"\n   Accepted bait: {', '.join(accepted)}")
                rows.append(line)
            return _fish_embed(f"📖 Fishing Journal · {discovered}/36 discovered · {start + 1}–{min(start + 6, 36)}",
                summary + "\n\n" + "\n".join(rows) + "\n\nUndiscovered fish keep their bait information hidden.")
        if self.page == "inventory":
            fish_lines = [f"🐟 **{_FISH_CATALOG[k]['name']}** ×{int(v)}" for k, v in player.get("fish", {}).items()
                if k in _FISH_CATALOG and int(v) > 0]
            bait_lines = [f"🪱 {cfg['name']} ×{int(player.get('bait', {}).get(key, 0))}" for key, cfg in _FISH_BAITS.items()]
            return _fish_embed("🎒 Fishing Inventory",
                ("\n".join(fish_lines) or "No fish yet.") + "\n\n" + "\n".join(bait_lines) +
                f"\n\n🌿 Sea Grass ×{int(player.get('sea_grass', 0))}\n" +
                "🧵 Materials: " + (", ".join(
                    f"{_FISH_MATERIALS.get(k, k)} ×{int(v)}"
                    for k, v in player.get("materials", {}).items() if int(v) > 0) or "None"))
        if self.page == "stats":
            stats = player.get("fishing_stats", {})
            return _fish_embed("📊 Fishing Statistics",
                f"**Attempts:** {int(stats.get('attempts', 0))}\n"
                f"**Successful catches:** {int(stats.get('catches', 0))}\n"
                f"**Escaped fish:** {int(stats.get('escapes', 0))}\n"
                f"**Treasure Chests:** {int(stats.get('treasure_chests', 0))}\n"
                f"**Sea Grass collected:** {int(stats.get('sea_grass', 0))}\n"
                f"**Fish sold:** {int(stats.get('fish_sold', 0))}\n"
                f"**Catnip earned:** {int(stats.get('catnip_earned', 0)):,}\n"
                f"**Total weight:** {float(stats.get('total_weight_kg', 0.0)):.2f} kg")
        if self.page == "chests":
            lines = [f"{cfg['emoji']} **{cfg['label']}** ×{int(player.get('treasure_chests', {}).get(key, 0))}" for key, cfg in _FISH_CHEST_TIERS.items()]
            items = player.get("treasure_items", {})
            lines.extend(f"💎 {name} ×{int(count)}" for name, count in items.items() if int(count) > 0)
            return _fish_embed("🧰 Fishing Treasure", "\n".join(lines) or "No treasure collected yet.")
        if self.page == "crafting":
            materials = player.get("materials", {})
            lines = [f"• {name}: **{int(materials.get(key, 0))}**"
                     for key, name in _FISH_MATERIALS.items()]
            selected = self.selected or "rod:ironbark"
            kind, _, key = selected.partition(":")
            if kind == "rod" and key in _FISH_ROD_RECIPES:
                recipe = _FISH_ROD_RECIPES[key]
                requirement = f"Previous rod: {_FISH_RODS[recipe['requires']]['name']}"
                costs, heading = recipe["cost"], _FISH_RODS[key]["name"]
            elif kind == "thread" and key in _FISH_THREAD_RECIPES:
                recipe = _FISH_THREAD_RECIPES[key]
                requirement, costs, heading = "Thread crafting", recipe["cost"], _FISH_MATERIALS[key]
            else:
                requirement, costs, heading = "Choose a recipe", {}, "Crafting"
            cost_lines = [f"• {_FISH_MATERIALS[item]} ×{amount}" for item, amount in costs.items()]
            return _fish_embed("🧵 Fishing Crafting",
                f"**Selected recipe:** {heading}\n{requirement}\n**Materials required:**\n" +
                ("\n".join(cost_lines) or "Choose a recipe.") +
                "\n\n**Your materials:**\n" + ("\n".join(lines) or "No materials yet.") +
                "\n\nCrafting is deterministic. Rods are permanent; the previous rod is not consumed.")

    async def navigate(self, interaction):
        choice = interaction.data["values"][0]
        if choice == "start":
            return await self.start_fishing(interaction)
        self.page = choice
        self.selected = None
        self.page_index = 0
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def back_home(self, interaction):
        self.page, self.phase, self.selected = "home", "menu", None
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def choose_rod(self, interaction):
        self.selected = interaction.data["values"][0]
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def confirm_rod(self, interaction):
        await interaction.response.defer()
        player = self.player()
        key = self.selected or player.get("rod", "woodland")
        cfg = _FISH_RODS[key]
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            before = _fish_copy.deepcopy(player)
            balance_key = (self.guild_id, self.user_id)
            had_balance = balance_key in economy_balances
            old_balance = economy_balances.get(balance_key)
            purchased = False
            if key in player.get("rods", []):
                player["rod"] = key
            elif cfg["kind"] == "shop" and cfg["price"] is not None:
                balance = economy_balance(*balance_key)
                if balance < cfg["price"]:
                    return await interaction.followup.send("Not enough Catnip for that rod.", ephemeral=True)
                economy_balances[balance_key] = balance - cfg["price"]
                player.setdefault("rods", []).append(key)
                player["rod"] = key
                purchased = True
            else:
                return await interaction.followup.send("That rod is not available yet. Its crafting recipe or treasure unlock is still pending.", ephemeral=True)
            if not await bd_save_data():
                player.clear(); player.update(before)
                if had_balance:
                    economy_balances[balance_key] = old_balance
                else:
                    economy_balances.pop(balance_key, None)
                return await interaction.followup.send("Rod change could not be saved; your gear and Catnip were restored.", ephemeral=True)
        if purchased:
            try:
                await economy_log(self.guild_id, title="🎣 Fishing rod purchased", fields=[
                    ("Member ID", self.user_id), ("Rod", cfg["name"]),
                    ("Cost", cfg["price"]), ("Balance after", economy_balance(*balance_key)),
                ])
            except Exception:
                log.exception("Fishing rod purchase saved but its economy log failed")
        self.page = "home"; self.selected = None; self.configure()
        await interaction.edit_original_response(embed=self.render(), view=self)

    async def feed_sea_grass(self, interaction):
        await interaction.response.defer()
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            player = self.player()
            before = _fish_copy.deepcopy(player)
            pet_fn = globals().get("_collectible_pet_ability")
            pet_info = pet_fn(self.guild_id, self.user_id) if callable(pet_fn) else {}
            pet_record = pet_info.get("pet") if isinstance(pet_info, dict) else None
            pet_before = _fish_copy.deepcopy(pet_record) if isinstance(pet_record, dict) else None
            ok, reason, details = _fish_feed_active_pet(self.guild_id, self.user_id, player)
            if not ok:
                messages = {
                    "no_sea_grass": "You don't have any Sea Grass to feed.",
                    "pet_system_unavailable": "The pet system is unavailable right now.",
                    "no_active_pet": "You need an active pet before feeding Sea Grass.",
                    "incompatible_pet": f"{details.get('species', 'That pet')} cannot eat Sea Grass.",
                }
                return await interaction.followup.send(messages.get(reason, "Sea Grass could not be used."), ephemeral=True)
            if not await bd_save_data():
                player.clear(); player.update(before)
                if isinstance(pet_record, dict) and isinstance(pet_before, dict):
                    pet_record.clear(); pet_record.update(pet_before)
                return await interaction.followup.send(
                    "Feeding could not be saved. Your Sea Grass and pet progress were restored.", ephemeral=True)
        self.configure()
        await interaction.edit_original_response(
            embed=_fish_embed("🌿 Pet fed",
                f"Your **{details['species']}** ate 1 Sea Grass and gained **{_FISH_SEAGRASS_PET_XP} XP**.\n"
                f"Pet level: **{details['level']}**. Your remaining Sea Grass: **{int(self.player().get('sea_grass', 0))}**."),
            view=self)

    async def choose_craft(self, interaction):
        self.selected = interaction.data["values"][0]
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def craft_selected(self, interaction):
        await interaction.response.defer()
        kind, _, recipe_id = (self.selected or "rod:ironbark").partition(":")
        if kind not in {"rod", "thread"}:
            return await interaction.followup.send("Choose a valid recipe first.", ephemeral=True)
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            player = self.player()
            before = _fish_copy.deepcopy(player)
            ok, reason, details = _fish_craft_recipe(player, recipe_id)
            if not ok:
                player.clear(); player.update(before)
                if reason == "already_owned":
                    message = "You already own that rod."
                elif reason == "missing_previous_rod":
                    message = f"You must own {_FISH_RODS[details['rod']]['name']} first."
                elif reason == "missing_materials":
                    missing = ", ".join(f"{_FISH_MATERIALS.get(k, k)} ×{v}" for k, v in details.items())
                    message = "You are missing: " + missing
                else:
                    message = "That recipe is unavailable."
                return await interaction.followup.send(message, ephemeral=True)
            if not await bd_save_data():
                player.clear(); player.update(before)
                return await interaction.followup.send("Crafting could not be saved. Your materials and ownership were restored.", ephemeral=True)
        message = (f"You crafted **{_FISH_RODS[recipe_id]['name']}**. It is permanently owned; equip it from Select Rod."
                   if reason == "rod_crafted" else f"You crafted **1 {_FISH_MATERIALS[recipe_id]}**.")
        self.page = "crafting"; self.configure()
        await interaction.edit_original_response(embed=_fish_embed("Crafting successful", message), view=self)

    async def buy_reinforced_thread(self, interaction):
        await interaction.response.defer()
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            player = self.player()
            balance_key = (self.guild_id, self.user_id)
            balance = economy_balance(*balance_key)
            if balance < 200:
                return await interaction.followup.send("You need 200 Catnip to buy Reinforced Thread.", ephemeral=True)
            before = _fish_copy.deepcopy(player)
            had_balance = balance_key in economy_balances
            old_balance = economy_balances.get(balance_key)
            economy_balances[balance_key] = balance - 200
            materials = player.setdefault("materials", {})
            materials["reinforced_thread"] = int(materials.get("reinforced_thread", 0)) + 1
            if not await bd_save_data():
                player.clear(); player.update(before)
                if had_balance:
                    economy_balances[balance_key] = old_balance
                else:
                    economy_balances.pop(balance_key, None)
                return await interaction.followup.send("Thread purchase could not be saved; Catnip and materials were restored.", ephemeral=True)
        try:
            await economy_log(self.guild_id, title="🧵 Reinforced Thread purchased", fields=[
                ("Member ID", self.user_id), ("Quantity", 1), ("Cost", 200),
                ("Balance after", economy_balance(*balance_key)),
            ])
        except Exception:
            log.exception("Reinforced Thread purchase saved but its economy log failed")
        self.page = "crafting"; self.configure()
        await interaction.edit_original_response(
            embed=_fish_embed("Thread purchased", "You bought **1 Reinforced Thread** for **200 Catnip**."), view=self)

    async def choose_bait(self, interaction):
        self.selected = interaction.data["values"][0]
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def confirm_bait(self, interaction):
        await interaction.response.defer()
        player = self.player()
        key = self.selected or player.get("selected_bait", "normal")
        cfg = _FISH_BAITS[key]
        if not cfg["enabled"]:
            return await interaction.followup.send("This bait is not available.", ephemeral=True)
        if int(player.get("bait", {}).get(key, 0)) < 1:
            return await interaction.followup.send("You don't own this bait yet. Use Buy 10 to purchase some.", ephemeral=True)
        before = _fish_copy.deepcopy(player)
        player["selected_bait"] = key
        if not await bd_save_data():
            player.clear(); player.update(before)
            return await interaction.followup.send("I couldn't save your bait selection; your previous selection was restored.", ephemeral=True)
        self.page = "home"; self.selected = None; self.configure()
        await interaction.edit_original_response(embed=self.render(), view=self)

    async def buy_bait(self, interaction):
        await interaction.response.defer()
        player = self.player()
        key = self.selected or player.get("selected_bait", "normal")
        cfg = _FISH_BAITS[key]
        if not cfg["enabled"] or not cfg.get("shop", False) or cfg["price"] is None:
            return await interaction.followup.send("This bait is not sold by the Fishing Merchant. Find it through its listed chest or quest sources.", ephemeral=True)
        quantity = 10
        cost = int(cfg["price"]) * quantity
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            balance_key = (self.guild_id, self.user_id)
            balance = economy_balance(*balance_key)
            if balance < cost:
                return await interaction.followup.send(f"You need {cost:,} Catnip to buy 10 {cfg['name']}.", ephemeral=True)
            before = _fish_copy.deepcopy(player)
            had_balance = balance_key in economy_balances
            old_balance = economy_balances.get(balance_key)
            economy_balances[balance_key] = balance - cost
            player.setdefault("bait", {})[key] = int(player.get("bait", {}).get(key, 0)) + quantity
            player["selected_bait"] = key
            if not await bd_save_data():
                player.clear(); player.update(before)
                if had_balance:
                    economy_balances[balance_key] = old_balance
                else:
                    economy_balances.pop(balance_key, None)
                return await interaction.followup.send("Bait purchase could not be saved; your Catnip and inventory were restored.", ephemeral=True)
        try:
            await economy_log(self.guild_id, title="🪱 Fishing bait purchased", fields=[
                ("Member ID", self.user_id), ("Bait", cfg["name"]),
                ("Quantity", quantity), ("Cost", cost),
                ("Balance after", economy_balance(*balance_key)),
            ])
        except Exception:
            log.exception("Fishing bait purchase saved but its economy log failed")
        self.page = "home"; self.selected = None; self.configure()
        await interaction.edit_original_response(embed=self.render(), view=self)

    async def previous_page(self, interaction):
        self.page_index = max(0, self.page_index - 1)
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def next_page(self, interaction):
        if self.page == "inventory":
            owned_count = sum(1 for key, count in self.player().get("fish", {}).items()
                              if key in _FISH_CATALOG and int(count) > 0)
            self.page_index = min(max(0, (owned_count - 1) // 25), self.page_index + 1)
        else:
            self.page_index = min(5, self.page_index + 1)
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def choose_sale(self, interaction):
        self.selected_fish = interaction.data["values"][0]
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def sell_selected(self, interaction):
        await interaction.response.defer()
        key = self.selected_fish
        player = self.player()
        if key not in _FISH_CATALOG or int(player.get("fish", {}).get(key, 0)) < 1:
            return await interaction.followup.send("You no longer own that fish.", ephemeral=True)
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            before = _fish_copy.deepcopy(player)
            balance_key = (self.guild_id, self.user_id)
            had_balance = balance_key in economy_balances
            old_balance = economy_balances.get(balance_key)
            pet_fn = globals().get("_collectible_pet_ability")
            pet = pet_fn(self.guild_id, self.user_id) if callable(pet_fn) else {}
            returned = 1 if pet.get("ability") == "penguin" and _fish_random.random() < float(pet.get("secondary_value", 0.0)) else 0
            sold = 1 - returned
            payout = _FISH_CATALOG[key]["value"] * sold
            if pet.get("ability") == "fish_sale":
                payout = int(payout * (1.0 + float(pet.get("value", 0.0))))
            elif pet.get("ability") == "all_rewards":
                bonus_fn = globals().get("collectible_pet_catnip_bonus")
                if callable(bonus_fn):
                    payout = bonus_fn(self.guild_id, self.user_id, payout)
            player["fish"][key] = int(player["fish"][key]) - sold
            stats = player.setdefault("fishing_stats", {})
            stats["fish_sold"] = int(stats.get("fish_sold", 0)) + sold
            stats["catnip_earned"] = int(stats.get("catnip_earned", 0)) + payout
            economy_balances[balance_key] = economy_balance(*balance_key) + payout
            if not await bd_save_data():
                player.clear(); player.update(before)
                if had_balance:
                    economy_balances[balance_key] = old_balance
                else:
                    economy_balances.pop(balance_key, None)
                return await interaction.followup.send("Sale could not be saved; your fish and Catnip were restored.", ephemeral=True)
        try:
            await economy_log(self.guild_id, title="🐟 Fish sold", fields=[
                ("Member ID", self.user_id), ("Fish", _FISH_CATALOG[key]["name"]),
                ("Quantity sold", sold), ("Catnip paid", payout),
                ("Balance after", economy_balance(*balance_key)),
            ])
        except Exception:
            log.exception("Fish sale saved but its economy log failed")
        self.page = "inventory"; self.selected_fish = None; self.configure()
        await interaction.edit_original_response(embed=_fish_embed("🐟 Fish Sold", f"Sold {sold} × {_FISH_CATALOG[key]['name']} for **{payout:,} Catnip**. {returned} fish returned by your pet."), view=self)

    async def choose_chest(self, interaction):
        self.selected = interaction.data["values"][0]
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    async def open_chest(self, interaction):
        await interaction.response.defer()
        tier = self.selected
        if tier not in _FISH_CHEST_TIERS:
            return await interaction.followup.send("Choose a chest first.", ephemeral=True)
        player = self.player()
        chests = player.setdefault("treasure_chests", {})
        if int(chests.get(tier, 0)) < 1:
            return await interaction.followup.send("You don't own a chest of that tier.", ephemeral=True)
        lock = _CINNAMON_SHOP_LOCKS.setdefault((self.guild_id, self.user_id), _fish_asyncio.Lock())
        async with lock:
            before = _fish_copy.deepcopy(player)
            balance_key = (self.guild_id, self.user_id)
            had_balance = balance_key in economy_balances
            old_balance = economy_balances.get(balance_key)
            cfg = _FISH_CHEST_TIERS[tier]
            outcome = _fish_random.choices(
                ("catnip", "bait", "collectible", "materials", "rod"),
                weights=_FISH_CHEST_REWARD_WEIGHTS, k=1)[0]
            message = ""
            if outcome == "catnip":
                amount = _fish_random.randint(*cfg["catnip"])
                economy_balances[balance_key] = economy_balance(*balance_key) + amount
                message = f"🌿 +{amount:,} Catnip"
            elif outcome == "bait":
                amount = _fish_random.randint(1, 3)
                bait_ids = {
                    "common": ("normal",),
                    "rare": ("glow", "frostpetal", "emberglow"),
                    "epic": ("tide", "frostpetal", "emberglow"),
                    "legendary": ("moon",),
                }[tier]
                bait_id = _fish_random.choice(bait_ids)
                player.setdefault("bait", {})[bait_id] = int(player["bait"].get(bait_id, 0)) + amount
                message = f"🪱 {amount}× {_FISH_BAITS[bait_id]['name']}"
            elif outcome == "collectible":
                item = _FISH_CHEST_COLLECTIBLES[tier]
                items = player.setdefault("treasure_items", {})
                items[item] = int(items.get(item, 0)) + 1
                message = f"💎 {item}"
            elif outcome == "materials":
                material_key = _fish_random.choice(_FISH_CHEST_MATERIAL_DROPS[tier])
                amount = _fish_random.randint(1, 3)
                materials = player.setdefault("materials", {})
                materials[material_key] = int(materials.get(material_key, 0)) + amount
                message = f"🪵 {amount}× {_FISH_MATERIALS[material_key]}"
            else:
                if "treasure" in player.setdefault("rods", []):
                    message = "✨ The chest contained a Treasure Rod charm, but you already own the Treasure Fishing Rod."
                    items = player.setdefault("treasure_items", {})
                    items["Treasure Rod Charm"] = int(items.get("Treasure Rod Charm", 0)) + 1
                else:
                    player["rods"].append("treasure")
                    message = "🎣 You discovered the **Treasure Fishing Rod**!"
            chests[tier] -= 1
            if chests[tier] <= 0:
                chests.pop(tier, None)
            if not await bd_save_data():
                player.clear(); player.update(before)
                if had_balance:
                    economy_balances[balance_key] = old_balance
                else:
                    economy_balances.pop(balance_key, None)
                return await interaction.followup.send("Chest opening could not be saved; your chest and rewards were restored.", ephemeral=True)
        self.page = "chests"; self.selected = None; self.configure()
        await interaction.edit_original_response(embed=_fish_embed("🎁 Treasure Chest Opened", message), view=self)

    async def start_fishing(self, interaction):
        await interaction.response.defer()
        async with self.lock():
            player = self.player()
            bait_id = player.get("selected_bait", "normal")
            old = player.get("fishing_session")
            if old:
                if _fish_time.time() - float(old.get("started_at", 0)) > 180:
                    player["fishing_session"] = None
                else:
                    return await interaction.followup.send("You already have an active fishing encounter.", ephemeral=True)
            if int(player.get("bait", {}).get(bait_id, 0)) < 1:
                return await interaction.followup.send("You're out of selected bait. Open Select Bait to buy more.", ephemeral=True)
            try:
                session = _fish_new_session(self.guild_id, self.user_id, bait_id)
            except ValueError as exc:
                return await interaction.followup.send(str(exc), ephemeral=True)
            before = _fish_copy.deepcopy(player)
            player["bait"][bait_id] -= 1
            player["fishing_session"] = session
            stats = player.setdefault("fishing_stats", {})
            stats["attempts"] = int(stats.get("attempts", 0)) + 1
            if not await bd_save_data():
                player.clear(); player.update(before)
                return await interaction.followup.send("Fishing attempt could not be saved. No bait was consumed.", ephemeral=True)
            self.session_id = session["id"]
            self.phase = "waiting"
            self.configure()
        await interaction.edit_original_response(
            embed=_fish_embed("🌊 The Fishing Grounds", "Your line is in the water. Wait for a bite..."),
            view=self)
        _fish_asyncio.create_task(self.bite_after(_fish_random.randint(_FISH_BITE_MIN_SECONDS, _FISH_BITE_MAX_SECONDS)))

    async def bite_after(self, seconds):
        await _fish_asyncio.sleep(seconds)
        async with self.lock():
            state = self.player().get("fishing_session")
            if not state or state.get("id") != self.session_id and self.session_id:
                return
            if state.get("phase") != "waiting":
                return
            state["phase"] = "bite"
            self.phase = "bite"
            self.configure()
            await bd_save_data()
        if self.message:
            try:
                await self.message.edit(embed=self.render(), view=self)
            except discord.HTTPException:
                pass
        _fish_asyncio.create_task(self.deadline("bite", _FISH_HOOK_SECONDS, self.session_id))

    async def deadline(self, phase, seconds, session_id=None, turn=None):
        await _fish_asyncio.sleep(seconds)
        async with self.lock():
            player = self.player()
            state = player.get("fishing_session")
            if not state or state.get("phase") != phase:
                return
            if session_id is not None and state.get("id") != session_id:
                return
            if turn is not None and int(state.get("turn", 0)) != int(turn):
                return
            player["fishing_session"] = None
            player.setdefault("fishing_stats", {})["escapes"] = int(player["fishing_stats"].get("escapes", 0)) + 1
            self.phase = "result"
            self.result_embed = _fish_embed("💨 The fish got away!", "You didn't react in time. The bait was consumed, but no reward was found.")
            self.configure()
            await bd_save_data()
        if self.message:
            try:
                await self.message.edit(embed=self.render(), view=self)
            except discord.HTTPException:
                pass

    async def hook(self, interaction):
        await interaction.response.defer()
        async with self.lock():
            player = self.player()
            state = player.get("fishing_session")
            if not state or state.get("phase") != "bite":
                return await interaction.followup.send("That bite has already passed.", ephemeral=True)
            state["phase"] = "fight"
            state["behaviour"] = _fish_random.choice(_FISH_BEHAVIOURS)[0]
            self.phase = "fight"
            self.configure()
            if not await bd_save_data():
                state["phase"] = "bite"
                self.phase = "bite"
                self.configure()
                return await interaction.followup.send("I couldn't save the hook. Try again.", ephemeral=True)
        await interaction.edit_original_response(embed=self.render(), view=self)
        _fish_asyncio.create_task(self.deadline("fight", _FISH_TURN_SECONDS, self.session_id, 0))

    async def fight(self, interaction, action, expected_turn):
        await interaction.response.defer()
        result = None
        async with self.lock():
            player = self.player()
            state = player.get("fishing_session")
            if not _fish_action_is_current(state, expected_turn):
                return await interaction.followup.send("That move belongs to an earlier turn. Use the latest REEL, HOLD or EASE buttons.", ephemeral=True)
            before = _fish_copy.deepcopy(player)
            rod = _FISH_RODS.get(player.get("rod"), _FISH_RODS["woodland"])
            correct = _fish_apply_action(state, action, catch_control=rod.get("catch_control", 0.0))
            if state["tension"] >= 100 or state["turn"] >= 8:
                player["fishing_session"] = None
                player.setdefault("fishing_stats", {})["escapes"] = int(player["fishing_stats"].get("escapes", 0)) + 1
                self.phase = "result"
                self.result_embed = _fish_embed("💨 The fish escaped!", "The line snapped or the fish got away. Better luck next cast.")
            elif state["stamina"] <= 0:
                result = _fish_finish_reward(self.guild_id, self.user_id, player, state)
                player["fishing_session"] = None
                self.phase = "result"
                if result["category"] == "fish":
                    fish = result["fish"]
                    self.result_embed = _fish_embed("🏆 Fish landed!",
                        f"🐟 **{fish['name']}**\n**Rarity:** {fish['rarity']}\n**Weight:** {result['weight']:.2f} kg\n"
                        f"**Sale value:** {fish['value']:,} Catnip\n" + ("📖 NEW JOURNAL ENTRY!" if result["new"] else "") +
                        (f"\n**Collection progress:** {result['milestones']}" if result["milestones"] else ""))
                elif result["category"] == "sea_grass":
                    self.result_embed = _fish_embed("🌿 Sea Grass collected!", f"You found **{result['amount']} Sea Grass**. Feed it to an active Parrot, Otter, Penguin, Snow Leopard, or Kraken for **+10 pet XP**.")
                else:
                    self.result_embed = _fish_embed("🧰 Treasure discovered!", f"You found a **{result['chest']['label']} Treasure Chest**. Open it from the Treasure Chests menu.")
            else:
                state["behaviour"] = _fish_random.choice(_FISH_BEHAVIOURS)[0]
            if not await bd_save_data():
                player.clear(); player.update(before)
                self.phase = "fight"
                self.configure()
                return await interaction.followup.send("Your fishing move could not be saved. The previous encounter state was restored.", ephemeral=True)
            self.configure()
        await interaction.edit_original_response(embed=self.render(), view=self)
        if self.phase == "fight":
            _fish_asyncio.create_task(self.deadline("fight", _FISH_TURN_SECONDS, self.session_id, int(self.player()["fishing_session"].get("turn", 0))))

    async def on_timeout(self):
        async with self.lock():
            player = self.player()
            state = player.get("fishing_session")
            if state:
                player["fishing_session"] = None
                stats = player.setdefault("fishing_stats", {})
                stats["escapes"] = int(stats.get("escapes", 0)) + 1
                await bd_save_data()

@bot.tree.command(name="fish", description="Open Cinnamon's interactive Fishing Grounds")
@app_commands.guild_only()
async def fish_command(interaction: discord.Interaction):
    player = _wlf_player(interaction.guild.id, interaction.user.id)
    if not player.get("bait"):
        player["bait"] = {"normal": 10}
    player.setdefault("bait", {}).setdefault("normal", 10)
    player.setdefault("selected_bait", "normal")
    player.setdefault("rods", ["woodland"])
    player.setdefault("rod", "woodland")
    player.setdefault("sea_grass", 0)
    player.setdefault("materials", {})
    player.setdefault("fishing_stats", {})
    view = _FishView(interaction.guild.id, interaction.user.id)
    await interaction.response.send_message(embed=view.render(), view=view, ephemeral=True)
    view.message = await interaction.original_response()
