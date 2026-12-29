"""Cinnamon's expansion systems: mystery boxes, crafting, Black Market and richer leaderboards."""

# This module is executed in main.py's shared namespace, after economy.py and
# the existing achievement/quest systems.  It intentionally reuses Cinnamon's
# existing Catnip and inventory instead of creating a second economy.

ADVANCED_FEATURES = globals().setdefault("advanced_features_data", {})
ADVANCED_FEATURES.setdefault("mystery_boxes", {})
ADVANCED_FEATURES.setdefault("crafted_counts", {})
ADVANCED_FEATURES.setdefault("mystery_opened", {})
ADVANCED_FEATURES.setdefault("custom_box_rewards", {})
ADVANCED_FEATURES.setdefault("black_market_purchases", {})

CRAFTING_ITEMS = {
    "moon_fish_scale": {"name": "Moonfish Scale", "price": 900, "emoji": "🌙", "description": "A shimmering scale found in very suspicious fish markets.", "max_per_person": 0, "shop_enabled": False},
    "golden_thread": {"name": "Golden Thread", "price": 1200, "emoji": "🧵", "description": "Ridiculously shiny thread. Cinnamon refuses to explain where it came from.", "max_per_person": 0, "shop_enabled": False},
    "star_dust": {"name": "Star Dust", "price": 1800, "emoji": "✨", "description": "Sparkly crafting dust with questionable cosmic origins.", "max_per_person": 0, "shop_enabled": False},
    "golden_fish": {"name": "Golden Fish", "price": 5000, "emoji": "🐠", "description": "A rare golden fish used in advanced recipes.", "max_per_person": 0, "shop_enabled": False},
    "fish_biscuits": {"name": "Fish Biscuits", "price": 3500, "emoji": "🍪", "description": "Crunchy handcrafted biscuits made for elite cats.", "max_per_person": 0, "shop_enabled": False},
    "cosmic_churu": {"name": "Cosmic Churu", "price": 6500, "emoji": "🥫", "description": "A suspiciously sparkly premium Churu.", "max_per_person": 0, "shop_enabled": False},
    "catnip_crown": {"name": "Catnip Crown", "price": 12000, "emoji": "👑", "description": "The unofficial crown of Cinnamon's economy elite.", "max_per_person": 1, "shop_enabled": False},
    "royal_tuna": {"name": "Royal Tuna", "price": 18000, "emoji": "🐟", "description": "Tuna fit for a cat who thinks she owns the server.", "max_per_person": 0, "shop_enabled": False},
}
for _item_id, _item in CRAFTING_ITEMS.items():
    ECONOMY_ITEMS.setdefault(_item_id, dict(_item))

CRAFTING_RECIPES = {
    "fish_biscuits": {
        "name": "Fish Biscuits",
        "emoji": "🍪",
        "output": "fish_biscuits",
        "ingredients": {"tuna": 2, "treat": 1},
        "description": "Turn ordinary snacks into fancy homemade biscuits.",
    },
    "cosmic_churu": {
        "name": "Cosmic Churu",
        "emoji": "🥫",
        "output": "cosmic_churu",
        "ingredients": {"churu": 2, "moon_fish_scale": 1, "star_dust": 1},
        "description": "A premium Churu infused with suspicious cosmic sparkle.",
    },
    "catnip_crown": {
        "name": "Catnip Crown",
        "emoji": "👑",
        "output": "catnip_crown",
        "ingredients": {"catnip_ball": 2, "golden_thread": 2, "star_dust": 1},
        "description": "Craft Cinnamon's unofficial symbol of economic dominance.",
    },
    "royal_tuna": {
        "name": "Royal Tuna",
        "emoji": "🐟",
        "output": "royal_tuna",
        "ingredients": {"tuna": 3, "golden_fish": 1, "golden_thread": 1},
        "description": "Only the fanciest tuna survives this recipe.",
    },
    "honey_fish_treat": {
        "name": "Honey Fish Treat",
        "emoji": "🍯",
        "output": "honey_fish_treat",
        "ingredients": {"fish_biscuits": 1, "golden_thread": 1},
        "description": "A sweet, crunchy treat wrapped with golden thread.",
    },
    "tuna_stew": {
        "name": "Tuna Stew",
        "emoji": "🍲",
        "output": "tuna_stew",
        "ingredients": {"royal_tuna": 1, "crystal_fishbone": 1},
        "description": "A warm premium meal simmered with a crystal fishbone.",
    },
    "pawberry_cake": {
        "name": "Pawberry Cake",
        "emoji": "🍰",
        "output": "pawberry_cake",
        "ingredients": {"dream_petals": 1, "honey_fish_treat": 1},
        "description": "A celebratory cake with dream petals and honeyed fish.",
    },
    "golden_bell_collar": {
        "name": "Golden Bell Collar",
        "emoji": "🔔",
        "output": "golden_bell_collar",
        "ingredients": {"golden_paw_charm": 1, "golden_thread": 1},
        "description": "A wearable collar with a tiny golden bell.",
    },
    "starlight_hat": {
        "name": "Starlight Hat",
        "emoji": "🎩",
        "output": "starlight_hat",
        "ingredients": {"moonstone": 1, "star_dust": 1},
        "description": "A magical hat stitched from moonlight and stardust.",
    },
    "dream_wings": {
        "name": "Dream Wings",
        "emoji": "🪽",
        "output": "dream_wings",
        "ingredients": {"moonstone": 1, "dream_petals": 1},
        "description": "A mythical pair of wings woven from dream petals.",
    },
    "moon_jelly": {
        "name": "Moon Jelly",
        "emoji": "🪼",
        "output": "moon_jelly",
        "ingredients": {"moon_fish_scale": 1, "dream_petals": 1},
        "description": "A luminous jelly treat with a soft moonlit glow.",
    },
}


# Apply administrator-managed recipes after built-in recipes are registered.
# The definitions live inside advanced_features_data and therefore travel in
# the same validated Upstash snapshot as the rest of Cinnamon's economy.
CUSTOM_RECIPE_KEY = "custom_crafting_recipes_v1"
DISABLED_RECIPE_KEY = "disabled_crafting_recipes_v1"
for _disabled_recipe_id in ADVANCED_FEATURES.get(DISABLED_RECIPE_KEY, []):
    CRAFTING_RECIPES.pop(str(_disabled_recipe_id), None)
for _custom_recipe_id, _custom_recipe in ADVANCED_FEATURES.get(CUSTOM_RECIPE_KEY, {}).items():
    if isinstance(_custom_recipe, dict):
        CRAFTING_RECIPES[str(_custom_recipe_id)] = dict(_custom_recipe)


def _box_reward_pool(guild_id: int, tier: str, pool_kind: str) -> list[str]:
    """Return a validated active reward pool from the shared item catalogue."""
    if tier not in BOX_TIERS or pool_kind not in ("items", "materials", "rare_items"):
        return []
    if pool_kind == "rare_items" and tier != "common":
        return []
    root = ADVANCED_FEATURES.get("custom_box_rewards", {})
    if not isinstance(root, dict):
        root = {}
    cfg = root.get(f"{int(guild_id)}:{tier}", {})
    if not isinstance(cfg, dict):
        cfg = {}
    disabled_raw = cfg.get(f"disabled_{pool_kind}", [])
    disabled = set(str(x) for x in disabled_raw) if isinstance(disabled_raw, (list, tuple, set)) else set()
    defaults = BOX_RARE_ITEM_POOL if pool_kind == "rare_items" else BOX_TIERS[tier].get(pool_kind, [])
    if not isinstance(defaults, list):
        defaults = []
    extra_raw = cfg.get(pool_kind, [])
    extra = extra_raw if isinstance(extra_raw, list) else []
    base = [str(x) for x in defaults if str(x) not in disabled]
    custom = [str(x) for x in extra if str(x) not in disabled]
    return list(dict.fromkeys(
        item_id for item_id in base + custom
        if isinstance(ECONOMY_ITEMS.get(item_id), dict)
    ))


def _weighted_box_choice(item_ids: list[str], weights: dict) -> str | None:
    """Pick from a box pool using positive per-item weights; defaults to 1."""
    if not item_ids:
        return None
    if weights is None:
        weights = {}
    elif not isinstance(weights, dict):
        return None
    usable = []
    values = []
    for item_id in item_ids:
        if item_id not in weights:
            weight = 1
        else:
            try:
                weight = int(weights[item_id])
            except (TypeError, ValueError):
                # A malformed explicit weight is excluded rather than silently
                # receiving an invented default chance.
                continue
        if isinstance(weights.get(item_id), bool) or weight <= 0:
            continue
        usable.append(item_id)
        values.append(min(weight, 1000000))
    if not usable:
        return None
    return random.choices(usable, weights=values, k=1)[0]

BLACK_MARKET_POOL = [
    "tuna", "treat", "churu", "catnip_ball", "fish",
    "moon_fish_scale", "golden_thread", "star_dust", "golden_fish",
    "fish_biscuits", "cosmic_churu", "catnip_crown", "royal_tuna", "honey_fish_treat", "tuna_stew", "pawberry_cake", "golden_bell_collar", "starlight_hat", "dream_wings", "moon_jelly",
]
# The shared catalogue is the source of truth. This one-time defaulting keeps
# the historic Black Market pool visible for legacy items without creating a
# second item catalogue; an explicit False always respects an admin's choice.
for _black_market_default_id in BLACK_MARKET_POOL:
    _black_market_default_item = ECONOMY_ITEMS.get(_black_market_default_id)
    if isinstance(_black_market_default_item, dict):
        _black_market_default_item.setdefault("black_market_enabled", True)

MYSTERY_REWARDS = [
    (29, "catnip_small"),
    (28, "item_common"),
    (14, "xp"),
    (12, "material"),
    (9, "catnip_big"),
    (6, "item_rare"),
    (2, "rare_crown"),
]

_mystery_roll_cooldowns = {}


def _af_key(guild_id, user_id):
    return f"{int(guild_id)}:{int(user_id)}"


BOX_TIERS = {
    "common": {"label":"Common", "emoji":"📦", "weight":70, "catnip":(250,900), "items":["treat","tuna","churu","catnip_ball","fish_biscuits"], "materials":["golden_thread","crystal_fishbone"]},
    "rare": {"label":"Rare", "emoji":"🎁", "weight":22, "catnip":(900,2400), "items":["golden_fish","royal_tuna","paw_treasure","golden_bell_collar"], "materials":["moon_fish_scale","star_dust","golden_paw_charm"]},
    "epic": {"label":"Epic", "emoji":"💜", "weight":7, "catnip":(2200,5500), "items":["starlight_hat","pawberry_cake","cinnamon_snow_globe"], "materials":["moonstone","dream_petals"]},
    "legendary": {"label":"Legendary", "emoji":"🌠", "weight":0.9, "catnip":(5000,10000), "items":["catnip_crown","dream_wings","moon_jelly"], "materials":["captured_star"]},
    "mythical": {"label":"Mythical", "emoji":"✨", "weight":0.1, "catnip":(10000,25000), "items":["captured_star","dream_wings"], "materials":["dream_petals","moonstone"]},
}
# Original Common-box rare-item pool; admins can now extend, weight or exclude it.
BOX_RARE_ITEM_POOL = ["fish", "golden_fish", "moon_fish_scale"]
EXPANSION_ITEMS = {
    "moonstone": ("Moonstone", "💎", "Epic", 7000, "A moonlit crafting gem.", 0),
    "crystal_fishbone": ("Crystal Fishbone", "🦴", "Uncommon", 1800, "A shimmering crafting ingredient.", 0),
    "golden_paw_charm": ("Golden Paw Charm", "🐾", "Rare", 4500, "Material for a golden collar.", 0),
    "dream_petals": ("Dream Petals", "🌸", "Legendary", 9000, "Rare petals from Cinnamon dreams.", 0),
    "tuna_stew": ("Tuna Stew", "🍲", "Uncommon", 2200, "A warm fishy meal.", 0),
    "pawberry_cake": ("Pawberry Cake", "🍰", "Rare", 4500, "A sweet celebration cake.", 0),
    "honey_fish_treat": ("Honey Fish Treat", "🍯", "Uncommon", 2000, "A sticky-sweet fish snack.", 0),
    "moon_jelly": ("Moon Jelly", "🪼", "Legendary", 11000, "A luminous premium treat.", 0),
    "paw_treasure": ("Paw Treasure", "🧰", "Rare", 5000, "A collectible treasure chest.", 1),
    "cinnamon_snow_globe": ("Cinnamon Snow Globe", "❄️", "Legendary", 12000, "A seasonal Cinnamon keepsake.", 1),
    "captured_star": ("Captured Star", "🌟", "Mythical", 25000, "An impossibly rare collectible.", 1),
    "golden_bell_collar": ("Golden Bell Collar", "🔔", "Rare", 6500, "A profile accessory with a golden bell.", 1),
    "starlight_hat": ("Starlight Hat", "🎩", "Epic", 9000, "A magical profile accessory.", 1),
    "dream_wings": ("Dream Wings", "🪽", "Mythical", 30000, "A mythical profile accessory.", 1),
    "purr_potion": ("Purr Potion", "🧪", "Rare", 5000, "Disabled: XP boost effect is not wired yet.", 0),
    "lucky_paw_clock": ("Lucky Paw Clock", "⏰", "Epic", 8000, "Disabled: reward boost effect is not wired yet.", 0),
    "treasure_map": ("Treasure Map", "🗺️", "Legendary", 15000, "Disabled: treasure hunt is not wired yet.", 0),
    "starry_elixir": ("Starry Elixir", "✨", "Mythical", 25000, "Disabled: XP effect is not wired yet.", 0),
}
for _item_id, (_name, _emoji, _rarity, _price, _description, _unique) in EXPANSION_ITEMS.items():
    ECONOMY_ITEMS.setdefault(_item_id, {"name": _name, "emoji": _emoji, "rarity": _rarity, "price": _price, "description": _description, "max_per_person": 1 if _unique else 0, "shop_enabled": False})
# Ensure every configured reward is present in the shared catalogue.
for _tier_cfg in BOX_TIERS.values():
    for _reward_id in _tier_cfg["items"] + _tier_cfg["materials"]:
        ECONOMY_ITEMS.setdefault(_reward_id, {"name": _reward_id.replace("_", " ").title(), "price": 1000, "emoji": "🐾", "description": "A Cinnamon Mystery Box reward.", "max_per_person": 0, "shop_enabled": False})

# Immutable source catalogue used only by the explicit dashboard restore action.
# It is captured after the core, GAG, crafting and mystery reward items register.
ECONOMY_BUILTIN_DEFAULTS = __import__("copy").deepcopy(ECONOMY_ITEMS)


def _box_count(guild_id, user_id, tier="common"):
    raw=ADVANCED_FEATURES["mystery_boxes"].get(_af_key(guild_id,user_id),0)
    if isinstance(raw,dict): return max(0,int(raw.get(tier,0)))
    return max(0,int(raw)) if tier=="common" else 0

def _set_box_count(guild_id,user_id,count,tier="common"):
    key=_af_key(guild_id,user_id); raw=ADVANCED_FEATURES["mystery_boxes"].get(key,0)
    if not isinstance(raw,dict): raw={"common":max(0,int(raw))}
    raw=dict(raw); raw[tier]=max(0,int(count)); raw={k:v for k,v in raw.items() if v>0}
    if raw: ADVANCED_FEATURES["mystery_boxes"][key]=raw
    else: ADVANCED_FEATURES["mystery_boxes"].pop(key,None)


MYSTERY_DROP_TIER_WEIGHTS = {"common": 70, "rare": 20, "epic": 7, "legendary": 2, "mythical": 1}
MYSTERY_SOURCE_CHANCES = {"work": 0.08, "daily": 0.12, "weekly": 0.18, "message": 0.002, "default": 0.04}

def _roll_box_tier():
    tiers = list(MYSTERY_DROP_TIER_WEIGHTS)
    return random.choices(tiers, weights=[MYSTERY_DROP_TIER_WEIGHTS[t] for t in tiers], k=1)[0]

async def advanced_maybe_award_box(guild_id: int, user, source: str, chance: float | None = None):
    """Award one tiered box using source-specific chances and rarity weights."""
    source_key = str(source).lower().split()[0]
    chance = MYSTERY_SOURCE_CHANCES.get(source_key, MYSTERY_SOURCE_CHANCES["default"]) if chance is None else max(0.0, min(1.0, float(chance)))
    pet_fn = globals().get("_collectible_pet_ability")
    pet = pet_fn(guild_id, user.id) if callable(pet_fn) else {}
    if pet.get("ability") == "mystery_chance" and source_key in {"work", "crime"}:
        chance = min(1.0, chance + float(pet.get("value", 0.0)))
    if random.random() >= chance:
        return False
    tier = _roll_box_tier()
    if pet.get("ability") == "box_upgrade" and random.random() < float(pet.get("value", 0.0)):
        tier_order = list(BOX_TIERS)
        if tier in tier_order and tier_order.index(tier) < len(tier_order) - 1:
            tier = tier_order[tier_order.index(tier) + 1]
    _set_box_count(guild_id, user.id, _box_count(guild_id, user.id, tier) + 1, tier)
    await bd_save_data()
    await economy_log(guild_id, title=f"{BOX_TIERS[tier]['emoji']} {BOX_TIERS[tier]['label']} Mystery Box earned", fields=[
        ("User", f"{user} ({user.id})"), ("Source", source), ("Tier", tier.title()), ("Owned", str(_box_count(guild_id, user.id, tier)))
    ])
    return tier

def _recipe_line(recipe_id, recipe):
    ingredients = []
    for item_id, qty in recipe["ingredients"].items():
        item = ECONOMY_ITEMS.get(item_id, {})
        ingredients.append(f"{item.get('emoji', '🐾')} {item.get('name', item_id)} ×{qty}")
    out = ECONOMY_ITEMS.get(recipe["output"], {})
    return f"{recipe['emoji']} **{recipe['name']}** — " + ", ".join(ingredients) + f" → {out.get('emoji','🐾')} **{out.get('name', recipe['output'])}**"


def _craft_embed(guild_id, user, recipe_id, quantity=1):
    recipe = CRAFTING_RECIPES[recipe_id]
    e = cinnamon_embed(f"{recipe['emoji']} {recipe['name']}", recipe["description"], color=CINNAMON_ORANGE, user=user, footer="Cinnamon Crafting")
    lines = []
    inv = economy_inventory_for(guild_id, user.id)
    for item_id, needed in recipe["ingredients"].items():
        item = ECONOMY_ITEMS[item_id]
        have = int(inv.get(item_id, 0))
        total = needed * quantity
        mark = "✅" if have >= total else "❌"
        lines.append(f"{mark} {item['emoji']} {item['name']}: **{have:,} / {total:,}**")
    cinnamon_field(e, "🧪 Ingredients", "\n".join(lines), False)
    output = ECONOMY_ITEMS[recipe["output"]]
    cinnamon_field(e, "📦 Output", f"{output['emoji']} **{output['name']} ×{quantity:,}**", True)
    return cinnamon_polish_embed(e)


async def craft_item(guild_id, user, recipe_id, quantity=1):
    recipe = CRAFTING_RECIPES.get(recipe_id)
    if not recipe:
        return False, "❌ I don't know that recipe. Use /craft to see the recipes."
    if not isinstance(recipe, dict):
        return False, "⚠️ This recipe is misconfigured. Ask an administrator to review it."
    output_id = str(recipe.get("output", "")).strip()
    ingredients = recipe.get("ingredients")
    if (output_id not in ECONOMY_ITEMS or not isinstance(ECONOMY_ITEMS.get(output_id), dict)
            or not isinstance(ingredients, dict) or not ingredients or len(ingredients) > 20):
        return False, "⚠️ This recipe is misconfigured. Ask an administrator to review it."
    validated_ingredients = {}
    for ingredient_id, raw_quantity in ingredients.items():
        if isinstance(raw_quantity, bool) or not (
                isinstance(raw_quantity, int)
                or (isinstance(raw_quantity, str) and raw_quantity.strip().isdigit())
        ):
            return False, "⚠️ This recipe has an invalid ingredient quantity. Ask an administrator to review it."
        try:
            needed = int(raw_quantity)
        except (TypeError, ValueError):
            return False, "⚠️ This recipe has an invalid ingredient quantity. Ask an administrator to review it."
        if (ingredient_id == output_id or ingredient_id not in ECONOMY_ITEMS
                or not isinstance(ECONOMY_ITEMS.get(ingredient_id), dict)
                or needed < 1 or needed > 999):
            return False, "⚠️ This recipe references an invalid ingredient. Ask an administrator to review it."
        validated_ingredients[str(ingredient_id)] = needed
    recipe = dict(recipe, output=output_id, ingredients=validated_ingredients,
                  name=str(recipe.get("name") or recipe_id))
    try:
        quantity = max(1, min(int(quantity), 25))
    except (TypeError, ValueError):
        return False, "❌ Craft quantity must be a whole number from 1 to 25."
    lock = _CINNAMON_SHOP_LOCKS.setdefault((int(guild_id), int(user.id)), asyncio.Lock())
    async with lock:
        inv = economy_inventory_for(guild_id, user.id)
        missing = []
        for item_id, needed in recipe["ingredients"].items():
            have = int(inv.get(item_id, 0))
            total = needed * quantity
            if have < total:
                item = ECONOMY_ITEMS.get(item_id, {"name": item_id.replace("_", " ").title(), "emoji": "📦"})
                missing.append(f"{item['emoji']} {item['name']}: need **{total}**, have **{have}**")
        if missing:
            return False, "❌ Not enough ingredients:\n" + "\n".join(missing)
        output = ECONOMY_ITEMS[recipe["output"]]
        max_owned = int(output.get("max_per_person", 0))
        if max_owned and int(inv.get(recipe["output"], 0)) + quantity > max_owned:
            return False, f"❌ You can own at most **{max_owned}× {output['name']}**."
        before_inventory = dict(inv)
        crafted_counts = ADVANCED_FEATURES.setdefault("crafted_counts", {})
        key = _af_key(guild_id, user.id)
        before_count = int(crafted_counts.get(key, 0))
        pet_fn = globals().get("_collectible_pet_ability")
        pet = pet_fn(guild_id, user.id) if callable(pet_fn) else {}
        preserved_all = (pet.get("ability") == "unbreakable_core"
                         and random.random() < float(pet.get("value", 0.0)))
        if not preserved_all:
            for item_id, needed in recipe["ingredients"].items():
                inv[item_id] = int(inv.get(item_id, 0)) - needed * quantity
                if inv[item_id] <= 0:
                    inv.pop(item_id, None)
        refunded_ingredient = None
        pet_fn = globals().get("_collectible_pet_ability")
        pet = pet_fn(guild_id, user.id) if callable(pet_fn) else {}
        if pet.get("ability") == "ingredient_refund" and random.random() < float(pet.get("value", 0.0)):
            consumed = [item_id for item_id, needed in recipe["ingredients"].items() if int(needed) * quantity > 0]
            if consumed:
                refunded_ingredient = random.choice(consumed)
                inv[refunded_ingredient] = int(inv.get(refunded_ingredient, 0)) + 1
        inv[recipe["output"]] = int(inv.get(recipe["output"], 0)) + quantity
        crafted_counts[key] = before_count + quantity
        try:
            saved = await bd_save_data()
        except Exception:
            saved = False
        if not saved:
            inv.clear()
            inv.update(before_inventory)
            if before_count:
                crafted_counts[key] = before_count
            else:
                crafted_counts.pop(key, None)
            return False, "⚠️ Cinnamon couldn't save this craft. Your ingredients and inventory were restored."
    await economy_log(guild_id, title="🔨 Item crafted", fields=[
        ("User", f"{user} ({user.id})"), ("Recipe", recipe["name"]),
        ("Quantity", str(quantity)), ("Output", f"{output['name']} ×{quantity}")
    ])
    if preserved_all:
        return True, f"🗿 **Golem's Unbreakable Core!** All ingredients were preserved. Crafted **{quantity:,}× {output['emoji']} {output['name']}**!"
    return True, f"✅ Crafted **{quantity:,}× {output['emoji']} {output['name']}**!"



@bot.tree.command(name="craft", description="Craft an item from ingredients")
@app_commands.guild_only()
@app_commands.describe(recipe="Recipe to craft", quantity="Number of crafts (1-25)")
async def craft_cmd(interaction: discord.Interaction, recipe: str, quantity: app_commands.Range[int, 1, 25] = 1):
    recipe_id = recipe.lower().strip()
    if recipe_id not in CRAFTING_RECIPES:
        matches = [k for k, r in CRAFTING_RECIPES.items() if r["name"].lower() == recipe_id]
        if len(matches) == 1:
            recipe_id = matches[0]
    if recipe_id not in CRAFTING_RECIPES:
        await interaction.response.send_message(embed=cinnamon_embed("🔨 Crafting Recipes", "\n".join(_recipe_line(k, r) for k, r in CRAFTING_RECIPES.items()), color=CINNAMON_ORANGE, footer="Cinnamon Crafting"), allowed_mentions=discord.AllowedMentions.none())
        return
    ok, message = await craft_item(interaction.guild.id, interaction.user, recipe_id, quantity)
    await interaction.response.send_message(embed=cinnamon_embed("🔨 Crafting Complete" if ok else "🔨 Crafting", message, color=CINNAMON_GREEN if ok else CINNAMON_RED, user=interaction.user, footer="Cinnamon Crafting"), allowed_mentions=discord.AllowedMentions.none())


async def craft_autocomplete(interaction, current: str):
    current = current.lower().strip()
    choices = [app_commands.Choice(name=f"{r['emoji']} {r['name']}", value=k) for k, r in CRAFTING_RECIPES.items() if current in k.lower() or current in r['name'].lower()]
    return choices[:25]
craft_cmd.autocomplete("recipe")(craft_autocomplete)


@bot.command(name="craft")
@commands.guild_only()
async def prefix_craft(ctx, recipe: str = "", quantity: int = 1):
    if not recipe:
        return await ctx.reply("🔨 **Crafting Recipes**\n" + "\n".join(_recipe_line(k, r) for k, r in CRAFTING_RECIPES.items()), mention_author=False)
    rid = recipe.lower().strip()
    if rid not in CRAFTING_RECIPES:
        return await ctx.reply("❌ Unknown recipe. Use `?craft` to see recipes.", mention_author=False)
    ok, message = await craft_item(ctx.guild.id, ctx.author, rid, quantity)
    await ctx.reply(message, mention_author=False)


# ---------------------------------------------------------------------------
# Mystery Boxes
# ---------------------------------------------------------------------------

def _weighted_reward(guild_id=None):
    """Roll a Common box outcome using server-configurable relative weights."""
    defaults = {kind: weight for weight, kind in MYSTERY_REWARDS}
    custom = (ADVANCED_FEATURES.get("custom_box_rewards", {}).get(f"{int(guild_id)}:common", {})
              if guild_id is not None else {})
    configured = custom.get("category_weights", {}) if isinstance(custom, dict) else {}
    kinds = list(defaults)
    weights = []
    for kind in kinds:
        try:
            weights.append(max(0, min(1000000, int(configured.get(kind, defaults[kind])))))
        except (TypeError, ValueError):
            weights.append(defaults[kind])
    if not any(weights):
        weights = [defaults[kind] for kind in kinds]
    return random.choices(kinds, weights=weights, k=1)[0]


def _record_mystery_reward_provenance(guild_id, user_id, item_id, tier, quantity=1):
    root = ADVANCED_FEATURES.setdefault("mystery_reward_provenance_v1", {})
    key = f"{int(guild_id)}:{int(user_id)}:{str(item_id)}"
    record = root.setdefault(key, {})
    record[str(tier)] = int(record.get(str(tier), 0)) + int(quantity)


async def _open_boxes_atomic(guild_id, user, tier, quantity):
    uid = int(user.id)
    key = (int(guild_id), uid)
    lock = _CINNAMON_SHOP_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        count = _box_count(guild_id, uid, tier)
        quantity = max(1, min(int(quantity), count))
        if count < quantity:
            return None, count, "You no longer own enough Mystery Boxes."
        inv_key = key
        had_inventory = inv_key in economy_inventory
        inventory = economy_inventory_for(guild_id, uid)
        before_inventory = __import__("copy").deepcopy(inventory)
        had_balance = key in economy_balances
        before_balance = economy_balances.get(key)
        had_xp = key in xp_data
        before_xp = xp_data.get(key)
        root_names = ("mystery_boxes", "mystery_opened", "mystery_reward_provenance_v1")
        root_before = {name: __import__("copy").deepcopy(ADVANCED_FEATURES.get(name, {})) for name in root_names}
        root_had = {name: name in ADVANCED_FEATURES for name in root_names}

        def rollback():
            if had_inventory:
                inventory.clear()
                inventory.update(before_inventory)
            else:
                economy_inventory.pop(inv_key, None)
            if had_balance:
                economy_balances[key] = before_balance
            else:
                economy_balances.pop(key, None)
            if had_xp:
                xp_data[key] = before_xp
            else:
                xp_data.pop(key, None)
            for name in root_names:
                if root_had[name]:
                    ADVANCED_FEATURES[name] = root_before[name]
                else:
                    ADVANCED_FEATURES.pop(name, None)

        try:
            rewards = []
            pet_fn = globals().get("_collectible_pet_ability")
            pet = pet_fn(guild_id, uid) if callable(pet_fn) else {}
            for _ in range(quantity):
                rewards.append(await _open_one(guild_id, user, tier))
                # Kitsune's bonus reward is a separate roll and cannot retrigger itself.
                if pet.get("ability") == "double_illusion" and random.random() < float(pet.get("value", 0.0)):
                    rewards.append("🦊 **Kitsune's Double Illusion!** " + await _open_one(guild_id, user, tier))
            _set_box_count(guild_id, uid, count - quantity, tier)
            opened_key = _af_key(guild_id, uid)
            ADVANCED_FEATURES["mystery_opened"][opened_key] = int(ADVANCED_FEATURES["mystery_opened"].get(opened_key, 0)) + quantity
            if not await bd_save_data():
                rollback()
                return None, count, "Cinnamon couldn't save the box opening. Your boxes, rewards, provenance and balance were restored."
            return rewards, _box_count(guild_id, uid, tier), None
        except Exception:
            rollback()
            raise


async def _open_one(guild_id, user, tier="common"):
    inv = economy_inventory_for(guild_id, user.id)
    custom = ADVANCED_FEATURES.get("custom_box_rewards", {}).get(f"{int(guild_id)}:{tier}", {})
    tier_items = _box_reward_pool(guild_id, tier, "items")
    tier_materials = _box_reward_pool(guild_id, tier, "materials")
    reward_weights = custom.get("weights", {}) if isinstance(custom.get("weights", {}), dict) else {}
    if tier != "common":
        cfg = BOX_TIERS[tier]
        distribution = custom.get("outcome_weights", {}) if isinstance(custom.get("outcome_weights", {}), dict) else {}
        defaults = {"catnip": 55, "items": 35, "materials": 10}
        outcomes = list(defaults)
        outcome_weights = []
        for outcome in outcomes:
            try:
                outcome_weights.append(max(0, min(1000000, int(distribution.get(outcome, defaults[outcome])))))
            except (TypeError, ValueError):
                outcome_weights.append(defaults[outcome])
        if not any(outcome_weights):
            outcome_weights = [defaults[outcome] for outcome in outcomes]
        outcome = random.choices(outcomes, weights=outcome_weights, k=1)[0]
        if outcome == "catnip":
            amount = random.randint(*cfg["catnip"])
            economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
            return f"🌿 **+{amount:,} Catnip**"
        pool = tier_items if outcome == "items" else tier_materials
        item_id = _weighted_box_choice(pool, reward_weights)
        if item_id is None:
            amount = random.randint(*cfg["catnip"])
            economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
            return f"🌿 **+{amount:,} Catnip**"
        item = ECONOMY_ITEMS[item_id]
        if outcome == "items":
            limit = int(item.get("max_per_person", 0))
            if limit and int(inv.get(item_id, 0)) >= limit:
                amount = random.randint(500, 1800)
                economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
                return f"🪙 Duplicate protection: **+{amount:,} Catnip** (already own {item['name']})"
        inv[item_id] = int(inv.get(item_id, 0)) + 1
        _record_mystery_reward_provenance(guild_id, user.id, item_id, tier, 1)
        return (f"{item['emoji']} **1× {item['name']}**" if outcome == "items"
                else f"🧪 **1× {item['name']}**")
    kind = _weighted_reward(guild_id)
    if kind == "catnip_small":
        amount = random.randint(250, 700)
        economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
        return f"🌿 **+{amount:,} Catnip**"
    if kind == "catnip_big":
        amount = random.randint(1200, 3000)
        economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
        return f"💰 **+{amount:,} Catnip**"
    if kind == "xp":
        amount = random.randint(100, 500)
        xp_data[(guild_id, user.id)] = int(xp_data.get((guild_id, user.id), 0)) + amount
        return f"⭐ **+{amount:,} XP**"
    if kind == "item_common":
        item_id = _weighted_box_choice(_box_reward_pool(guild_id, "common", "items"), ADVANCED_FEATURES.get("custom_box_rewards", {}).get(f"{int(guild_id)}:common", {}).get("weights", {}))
        if item_id is None:
            amount = random.randint(250, 700)
            economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
            return f"🌿 **+{amount:,} Catnip**"
        qty = random.randint(1, 3)
        inv[item_id] = int(inv.get(item_id, 0)) + qty
        _record_mystery_reward_provenance(guild_id, user.id, item_id, "common", qty)
        item = ECONOMY_ITEMS[item_id]
        return f"{item['emoji']} **{qty}× {item['name']}**"
    if kind == "item_rare":
        item_id = _weighted_box_choice(_box_reward_pool(guild_id, "common", "rare_items"), ADVANCED_FEATURES.get("custom_box_rewards", {}).get(f"{int(guild_id)}:common", {}).get("weights", {}))
        if item_id is None:
            amount = random.randint(1200, 3000)
            economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
            return f"🌿 **+{amount:,} Catnip**"
        qty = random.randint(1, 2)
        inv[item_id] = int(inv.get(item_id, 0)) + qty
        _record_mystery_reward_provenance(guild_id, user.id, item_id, "common", qty)
        item = ECONOMY_ITEMS[item_id]
        return f"{item['emoji']} **{qty}× {item['name']}**"
    if kind == "material":
        item_id = _weighted_box_choice(_box_reward_pool(guild_id, "common", "materials"), ADVANCED_FEATURES.get("custom_box_rewards", {}).get(f"{int(guild_id)}:common", {}).get("weights", {}))
        if item_id is None:
            amount = random.randint(250, 700)
            economy_balances[(guild_id, user.id)] = economy_balance(guild_id, user.id) + amount
            return f"🌿 **+{amount:,} Catnip**"
        qty = random.randint(1, 2)
        inv[item_id] = int(inv.get(item_id, 0)) + qty
        _record_mystery_reward_provenance(guild_id, user.id, item_id, "common", qty)
        item = ECONOMY_ITEMS[item_id]
        return f"🧪 **{qty}× {item['name']}**"
    if int(inv.get("catnip_crown", 0)) >= 1:
        inv["golden_fish"] = int(inv.get("golden_fish", 0)) + 1
        _record_mystery_reward_provenance(guild_id, user.id, "golden_fish", "common", 1)
        return "🐠 **1× Golden Fish** — duplicate legendary converted."
    inv["catnip_crown"] = 1
    _record_mystery_reward_provenance(guild_id, user.id, "catnip_crown", "common", 1)
    return "👑 **1× Catnip Crown** — legendary!"


# Admin controls for granting Mystery Boxes and extending tier reward pools.
@bot.tree.command(name="mystery", description="Open your earned Cinnamon Mystery Boxes")
@app_commands.guild_only()
@app_commands.describe(action="open or check", quantity="How many boxes to open", tier="Mystery Box tier")
@app_commands.choices(action=[app_commands.Choice(name="Open boxes", value="open"), app_commands.Choice(name="Check boxes", value="check")])
@app_commands.choices(tier=[app_commands.Choice(name="Common",value="common"),app_commands.Choice(name="Rare",value="rare"),app_commands.Choice(name="Epic",value="epic"),app_commands.Choice(name="Legendary",value="legendary"),app_commands.Choice(name="Mythical",value="mythical")])
async def mystery_cmd(interaction: discord.Interaction, action: app_commands.Choice[str] | None = None, quantity: app_commands.Range[int, 1, 5] = 1, tier: app_commands.Choice[str] | None = None):
    action_value = action.value if action else "check"
    tier_value = tier.value if tier else "common"
    count = _box_count(interaction.guild.id, interaction.user.id, tier_value)
    if action_value == "check":
        lines = [f"{cfg['emoji']} {cfg['label']}: **{_box_count(interaction.guild.id, interaction.user.id, name)}**" for name,cfg in BOX_TIERS.items()]
        e = cinnamon_embed("🎁 Mystery Boxes", "\n".join(lines), color=CINNAMON_ORANGE, user=interaction.user, footer="Cinnamon Mystery Boxes")
        e.add_field(name="Reward odds", value="Reward type probabilities and individual item weights are configurable by server administrators in the Shop & Items Workshop.")
        e.add_field(name="How to earn them", value="Daily rewards, work shifts, and normal server activity can occasionally award boxes. Drop chances vary by source; higher tiers are much rarer.")
        await interaction.response.send_message(embed=cinnamon_polish_embed(e), ephemeral=True)
        return
    if count <= 0:
        await interaction.response.send_message("🎁 You don't have any Mystery Boxes yet. Keep using Cinnamon's normal systems to earn one!", ephemeral=True)
        return
    quantity = min(quantity, count)
    rewards, remaining, error = await _open_boxes_atomic(
        interaction.guild.id, interaction.user, tier_value, quantity)
    if error:
        return await cinnamon_send(interaction, error, ephemeral=True)
    await economy_log(interaction.guild.id, title=f"{BOX_TIERS[tier_value]['emoji']} {BOX_TIERS[tier_value]['label']} Mystery Box opened", fields=[("User", f"{interaction.user} ({interaction.user.id})"), ("Opened", str(quantity)), ("Remaining", str(remaining))])
    e = cinnamon_embed("🎁 Mystery Box Results", "Cinnamon shook the box very aggressively.\n\n" + "\n".join(f"• {r}" for r in rewards), color=CINNAMON_GOLD, user=interaction.user, footer="Cinnamon Mystery Boxes")
    e.add_field(name="Boxes remaining", value=f"**{remaining}**")
    await interaction.response.send_message(embed=cinnamon_polish_embed(e), allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="mystery", aliases=["boxes", "box"])
@commands.guild_only()
async def prefix_mystery(ctx, action: str = "check", quantity: int = 1, tier: str = "common"):
    tier = tier.lower().strip()
    if tier not in BOX_TIERS:
        return await ctx.reply("❌ Tier must be common, rare, epic, legendary, or mythical.", mention_author=False)
    cfg = BOX_TIERS[tier]
    count = _box_count(ctx.guild.id, ctx.author.id, tier)
    if action.lower() != "open":
        lines = [f"{c['emoji']} {c['label']}: **{_box_count(ctx.guild.id, ctx.author.id, t)}**" for t,c in BOX_TIERS.items()]
        return await ctx.reply("🎁 **Mystery Boxes**\n" + "\n".join(lines) + f"\n\nSelected: **{cfg['label']}** ({count})\nOdds: tiered reward pools; duplicate-limited collectibles convert to Catnip.", mention_author=False)
    if count <= 0:
        return await ctx.reply(f"🎁 You have no {cfg['label']} boxes.", mention_author=False)
    try:
        quantity = max(1, min(int(quantity), 5, count))
    except (TypeError, ValueError):
        return await ctx.reply("❌ Quantity must be a number from 1 to 5.", mention_author=False)
    rewards, remaining, error = await _open_boxes_atomic(ctx.guild.id, ctx.author, tier, quantity)
    if error:
        return await ctx.reply("❌ " + error, mention_author=False)
    await economy_log(ctx.guild.id, title=f"{cfg['emoji']} {cfg['label']} box opened", fields=[("User", f"{ctx.author} ({ctx.author.id})"), ("Tier", tier.title()), ("Opened", str(quantity)), ("Remaining", str(remaining)), ("Rewards", "; ".join(rewards)[:900])])
    await ctx.reply(f"{cfg['emoji']} **{cfg['label']} Mystery Box Results**\n" + "\n".join(f"• {r}" for r in rewards) + f"\n\nBoxes remaining: **{remaining}**", mention_author=False)

# ---------------------------------------------------------------------------
# Black Market
# ---------------------------------------------------------------------------

def _market_date():
    return cinnamon_now().date().isoformat()


def _market(guild_id):
    date = _market_date()
    state = ADVANCED_FEATURES.setdefault("black_market", {})
    current = state.get(str(guild_id))
    if isinstance(current, dict) and current.get("date") == date and isinstance(current.get("stock"), dict):
        # Remove entries whose shared catalogue item was deleted or opted out
        # after today's rotation was generated.
        current["stock"] = {
            str(item_id): listing for item_id, listing in current["stock"].items()
            if isinstance(ECONOMY_ITEMS.get(str(item_id)), dict)
            and ECONOMY_ITEMS[str(item_id)].get("black_market_enabled", str(item_id) in BLACK_MARKET_POOL)
            and isinstance(listing, dict)
        }
        return current
    rng = random.Random(f"cinnamon-market:{guild_id}:{date}")
    pool = [
        str(item_id) for item_id, item in ECONOMY_ITEMS.items()
        if isinstance(item, dict)
        and item.get("black_market_enabled", str(item_id) in BLACK_MARKET_POOL)
    ]
    rng.shuffle(pool)
    selected = pool[:7]
    stock = {}
    for item_id in selected:
        item = ECONOMY_ITEMS[item_id]
        base = max(100, int(item.get("price", 1000)))
        multiplier = rng.choice([0.65, 0.8, 0.9, 1.1, 1.25, 1.5])
        stock[item_id] = {"quantity": rng.randint(1, 6), "price": max(100, int(base * multiplier))}
    current = {"date": date, "stock": stock}
    state[str(guild_id)] = current
    return current


class BlackMarketView(discord.ui.View):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=300); self.guild_id = guild_id; self.user_id = user_id
        market = _market(guild_id)
        options = []
        for item_id, listing in market["stock"].items():
            item = ECONOMY_ITEMS[item_id]
            options.append(discord.SelectOption(label=item["name"][:100], value=item_id, emoji=item.get("emoji", "🐾"), description=f"{listing['price']:,} Catnip • {listing['quantity']} in stock"))
        if options:
            select = discord.ui.Select(placeholder="Choose an item to buy", options=options, min_values=1, max_values=1)
            select.callback = self._buy
            self.add_item(select)
        close = discord.ui.Button(label="Close", emoji="✖️", style=discord.ButtonStyle.danger)
        close.callback = self._close; self.add_item(close)

    async def _guard(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("🐾 This Black Market panel belongs to the person who opened it.", ephemeral=True); return False
        return True

    async def _buy(self, interaction):
        if not await self._guard(interaction):
            return
        item_id = str((interaction.data.get("values") or [""])[0])
        lock = _CINNAMON_SHOP_LOCKS.setdefault((int(self.guild_id), int(self.user_id)), asyncio.Lock())
        async with lock:
            market = _market(self.guild_id)
            listing = market["stock"].get(item_id)
            item = ECONOMY_ITEMS.get(item_id)
            if (not isinstance(item, dict)
                    or not item.get("black_market_enabled", item_id in BLACK_MARKET_POOL)
                    or not isinstance(listing, dict)
                    or int(listing.get("quantity", 0)) <= 0):
                await interaction.response.send_message("🕶️ That listing is no longer available.", ephemeral=True)
                return
            price = int(listing.get("price", 0))
            balance_key = (self.guild_id, self.user_id)
            balance = economy_balance(self.guild_id, self.user_id)
            if price < 1:
                await interaction.response.send_message("🕶️ That listing has an invalid price. Please contact an administrator.", ephemeral=True)
                return
            if balance < price:
                await interaction.response.send_message(f"🕶️ You need **{price:,} Catnip**, but you only have **{balance:,}**.", ephemeral=True)
                return
            inv = economy_inventory_for(self.guild_id, self.user_id)
            limit = int(item.get("max_per_person", 0))
            if limit and int(inv.get(item_id, 0)) + 1 > limit:
                await interaction.response.send_message(f"🕶️ You can only own **{limit}× {item['name']}**.", ephemeral=True)
                return

            receipt_root = ADVANCED_FEATURES.setdefault("black_market_purchase_receipts_v1", {})
            if not isinstance(receipt_root, dict):
                await interaction.response.send_message("⚠️ Purchase records are unavailable. Please try again later.", ephemeral=True)
                return
            receipt_key = str(self.guild_id)
            receipts = receipt_root.setdefault(receipt_key, [])
            if not isinstance(receipts, list):
                await interaction.response.send_message("⚠️ Purchase records are malformed. Please contact an administrator.", ephemeral=True)
                return
            interaction_id = str(getattr(interaction, "id", "") or "")
            if interaction_id and interaction_id in receipts:
                await interaction.response.send_message("That purchase request was already processed.", ephemeral=True)
                return

            old_balance = economy_balances.get(balance_key)
            old_inventory = dict(inv)
            old_stock = int(listing.get("quantity", 0))
            old_receipts = list(receipts)
            purchase_key = _af_key(self.guild_id, self.user_id)
            purchases = ADVANCED_FEATURES.setdefault("black_market_purchases", {})
            old_purchase_count = purchases.get(purchase_key)
            economy_balances[balance_key] = balance - price
            inv[item_id] = int(inv.get(item_id, 0)) + 1
            listing["quantity"] = old_stock - 1
            purchases[purchase_key] = int(old_purchase_count or 0) + 1
            if interaction_id:
                receipts.append(interaction_id)
                del receipts[:-500]
            try:
                saved = await bd_save_data()
                if not saved:
                    raise RuntimeError("Black Market purchase save was not confirmed.")
            except Exception:
                if old_balance is None:
                    economy_balances.pop(balance_key, None)
                else:
                    economy_balances[balance_key] = old_balance
                inv.clear()
                inv.update(old_inventory)
                listing["quantity"] = old_stock
                receipts[:] = old_receipts
                if old_purchase_count is None:
                    purchases.pop(purchase_key, None)
                else:
                    purchases[purchase_key] = old_purchase_count
                log.exception("Black Market purchase rolled back after storage failure")
                await interaction.response.send_message(
                    "⚠️ Cinnamon couldn't save that purchase. Your Catnip, inventory and market stock were restored.",
                    ephemeral=True,
                )
                return

        await economy_log(self.guild_id, title="🕶️ Black Market purchase", fields=[
            ("User", f"{interaction.user} ({self.user_id})"), ("Item", item["name"]),
            ("Price", f"{price:,} Catnip"), ("Stock left", str(listing["quantity"])),
            ("Result", "success"),
        ])
        await interaction.response.send_message(
            f"🕶️ Bought **1× {item['emoji']} {item['name']}** for **{price:,} Catnip**. Cinnamon saw nothing.",
            ephemeral=True,
        )

    async def _close(self, interaction):
        if not await self._guard(interaction): return
        for child in self.children: child.disabled = True
        await interaction.response.edit_message(view=self)


@bot.tree.command(name="black-market", description="Visit Cinnamon's rotating Black Market")
@app_commands.guild_only()
async def black_market_cmd(interaction: discord.Interaction):
    market = _market(interaction.guild.id)
    e = cinnamon_embed("🕶️ Cinnamon's Black Market", "A rotating market with limited stock. Listings change every day.", color=0x2F3136, user=interaction.user, footer=f"Black Market • {market['date']} • Daily rotation")
    lines=[]
    for item_id, listing in market["stock"].items():
        item=ECONOMY_ITEMS[item_id]; lines.append(f"{item['emoji']} **{item['name']}** — **{listing['price']:,} Catnip** · Stock **{listing['quantity']}**")
    e.add_field(name="Today's Listings", value="\n".join(lines) or "Sold out.", inline=False)
    await interaction.response.send_message(embed=cinnamon_polish_embed(e, footer="Cinnamon Black Market • Rotates daily"), view=BlackMarketView(interaction.guild.id, interaction.user.id), allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="blackmarket", aliases=["black-market"])
@commands.guild_only()
async def prefix_black_market(ctx):
    market = _market(ctx.guild.id)
    lines=[]
    for item_id, listing in market["stock"].items():
        item=ECONOMY_ITEMS[item_id]; lines.append(f"{item['emoji']} **{item['name']}** — **{listing['price']:,} Catnip** · Stock **{listing['quantity']}**")
    await ctx.reply("🕶️ **Cinnamon's Black Market**\n" + "\n".join(lines) + "\n\nUse `/black-market` for the interactive purchase panel.", mention_author=False)


# Normal activity can very occasionally discover a box. This listener is kept
# deliberately rare so it doesn't spam users or create a huge economy faucet.
@bot.listen("on_message")
async def advanced_mystery_message_listener(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    key = (message.guild.id, message.author.id)
    now = time.time()
    if now - float(_mystery_roll_cooldowns.get(key, 0)) < 900:
        return
    _mystery_roll_cooldowns[key] = now
    if random.random() <= 0.03:
        _set_box_count(message.guild.id, message.author.id, _box_count(message.guild.id, message.author.id) + 1)
        await bd_save_data()
        try:
            await message.channel.send(f"🎁 {message.author.mention} found a **Mystery Box**! Use `/mystery` to check it.", allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass


# Missing work helper in older builds: define it here so both slash and prefix
# work commands use the same economy implementation.
WORK_MESSAGES = [
    "💼 You **organized Cinnamon's tuna paperwork** and earned **{amount:,} Catnip**.",
    "💼 You **guarded the sacred cat tree** and earned **{amount:,} Catnip**.",
    "💼 You **sorted Cinnamon's treat drawer** and earned **{amount:,} Catnip**.",
    "💼 You **answered Cinnamon's completely unnecessary emails** and earned **{amount:,} Catnip**.",
    "💼 You **polished the server's imaginary golden bowl** and earned **{amount:,} Catnip**.",
]

async def economy_do_work(guild_id: int, user):
    remaining = economy_cooldown_remaining(guild_id, user.id, "work")
    if remaining:
        return False, 0, f"⏳ Cinnamon already has you on shift. Come back in **{remaining // 60}m {remaining % 60}s**."
    amount = random.randint(ECONOMY_WORK_MIN, ECONOMY_WORK_MAX)
    pet_fn = globals().get("_collectible_pet_ability")
    pet = pet_fn(guild_id, user.id) if callable(pet_fn) else {}
    if pet.get("ability") == "work_income":
        amount += int(amount * float(pet.get("value", 0.0)))
    elif pet.get("ability") == "all_rewards":
        bonus_fn = globals().get("collectible_pet_catnip_bonus")
        if callable(bonus_fn):
            amount = bonus_fn(guild_id, user.id, amount)
    found_ingredient = None
    if pet.get("ability") == "forage" and random.random() < float(pet.get("value", 0.0)):
        recipes = globals().get("CRAFTING_RECIPES", {})
        ingredients = sorted({item_id for recipe in recipes.values() if isinstance(recipe, dict) for item_id in (recipe.get("ingredients", {}) or {})})
        if ingredients:
            found_ingredient = random.choice(ingredients)
            inv = economy_inventory_for(guild_id, user.id)
            inv[found_ingredient] = int(inv.get(found_ingredient, 0)) + 1
    steal_fn = globals().get("collectible_pet_raccoon_steal")
    stolen_item = steal_fn(guild_id, user.id) if callable(steal_fn) else None
    economy_cooldowns[(guild_id, user.id, "work")] = time.time() + ECONOMY_WORK_COOLDOWN
    before = economy_balance(guild_id, user.id)
    economy_balances[(guild_id, user.id)] = before + amount
    try:
        s = achievement_stats(guild_id, user.id)
        s["work_sessions"] = int(s.get("work_sessions", 0)) + 1
        s["lifetime_catnip"] = int(s.get("lifetime_catnip", 0)) + amount
        await achievement_check_all(guild_id, user.id)
    except Exception:
        pass
    box = await advanced_maybe_award_box(guild_id, user, "work", chance=0.12)
    await bd_save_data()
    await economy_log(guild_id, title="💼 Work completed", fields=[("User", f"{user} ({user.id})"), ("Earned", f"+{amount:,} Catnip"), ("Balance", f"{before+amount:,}"), ("Mystery Box", "Yes" if box else "No"), ("Foraged ingredient", str(found_ingredient or "None")), ("Raccoon theft", str(stolen_item or "None"))])
    message = random.choice(WORK_MESSAGES).format(amount=amount)
    if box:
        message += " 🎁 Cinnamon also found a Mystery Box in your paperwork."
    if found_ingredient:
        message += f" 🦌 Your Deer found a bonus crafting ingredient: **{ECONOMY_ITEMS.get(found_ingredient, {}).get('name', found_ingredient)}**."
    if stolen_item:
        message += f" 🦝 Your Raccoon snatched **{stolen_item}** from Cinnamon's shop!"
    return True, amount, message
