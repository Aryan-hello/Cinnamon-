"""Cinnamon Adventures fishing gameplay.

Loaded by main.py into the same namespace as Cinnamon's economy and storage.
No second bot, database, or slash-command tree. Adventure state is serialized
inside advanced_features_data by the existing bd_save_data implementation.
"""
import random as _wlf_random
import time as _wlf_time
import copy as _wlf_copy
import math as _wlf_math

_WLF_AREAS = (
    ('whispering_woods', 'Whispering Woods', 'Woodland Fishing Pier', 'woodland_fishing_pier'),
    ('quiet_shore', 'Quiet Shore', 'Sunlit Fishing Shore', None),
    ('stoneback_highlands', 'Stoneback Highlands', 'Highland Riverbend', None),
    ('moonlit_marsh', 'Moonlit Marsh', 'Moonlit Fishing Pool', 'moonlit_fishing_pool'),
    ('frostfall_pass', 'Frostfall Pass', 'Frostfall Fishing Spot', 'frostfall_fishing_spot'),
    ('forgotten_ruins', 'Forgotten Ruins', 'Ruins Fishing Pool', 'ruins_fishing_pool'),
)
_WLF_RARITIES = ('Common', 'Uncommon', 'Rare', 'Epic', 'Legendary', 'Mythical')
_WLF_CHANCES = (54, 25, 12, 6, 2.5, .5)
_WLF_FISH_NAMES = (
    ('Moss Minnow', 'Fern Perch', 'Willow Trout', 'Bramble Koi', 'Aurora Salmon', 'Forest Spirit Koi'),
    ('Sand Darter', 'Coral Carp', 'Pearl Snapper', 'Tidecrest Ray', 'Crown Tuna', 'Celestial Whale'),
    ('Stone Loach', 'Mountain Sprat', 'Silverfin Pike', 'Cliffscale Bass', 'Sunspire Sturgeon', 'Abyssal Dragonfish'),
    ('Mist Guppy', 'Lunar Eel', 'Glowfin Tetra', 'Marsh Phantom', 'Starlight Jellyfish', 'Moonveil Leviathan'),
    ('Frost Smelt', 'Snowtail Trout', 'Iceglass Char', 'Glacier Koi', 'Winterking Salmon', 'Polar Phoenixfish'),
    ('Relic Minnow', 'Mosaic Bream', 'Ancient Gar', 'Runeshell Catfish', 'Golden Ruins Arowana', "Cinnamon's Golden Fish"),
)
_WLF_VALUES = {'Common': 35, 'Uncommon': 75, 'Rare': 150, 'Epic': 400, 'Legendary': 1500, 'Mythical': 5000}
_WLF_COLOR = 0xD89138
_WLF_RODS = (
    {'id':'twig','name':'Woodland Rod','price':0,'bonus':0,'description':'A sturdy first rod. Every explorer starts with one.'},
    {'id':'silver','name':'Silverstream Rod','price':1250,'bonus':1.8,'description':'Improves the odds of uncommon and rarer catches.'},
    {'id':'starlit','name':'Starlit Rod','price':5500,'bonus':4.5,'description':'An enchanted rod that favors rare catches.'},
)
_WLF_BAIT = (
    {'id':'normal','name':'Normal Bait','price':10,'bonus':0,'description':'Basic bait. 10 cost 100 Catnip.'},
    {'id':'glow','name':'Glowworm Bait','price':35,'bonus':1.4,'description':'Specialist bait for rare catches.'},
    {'id':'tide','name':'Tide Pearl Bait','price':55,'bonus':2.0,'description':'Specialist bait favored by powerful fish.'},
    {'id':'moon','name':'Moonblossom Bait','price':85,'bonus':2.8,'description':'Premium bait with the highest rarity boost.'},
)
_WLF_MERCHANTS = {'rod':'Fishing Rod Merchant','bait':'Fishing Bait Merchant'}
_WLF_TREASURE_ROLE = 'Adventure • Treasure Hunter'
_WLF_SHOP_SECONDS = 2 * 60 * 60
_WLF_PURCHASE_LOCKS = {}
_WLF_SHOP_NAMES = {'rod': 'fishing-rod-merchant', 'bait': 'fishing-bait-merchant'}
_WLF_FISH = {}
for _wlf_idx, _wlf_area in enumerate(_WLF_AREAS):
    for _wlf_ri, _wlf_fish_name in enumerate(_WLF_FISH_NAMES[_wlf_idx]):
        _wlf_key = f'{_wlf_area[0]}:{_wlf_ri}'
        _WLF_FISH[_wlf_key] = {
            'name':_wlf_fish_name,'rarity':_WLF_RARITIES[_wlf_ri],
            'area':_wlf_area[0], 'value':_WLF_VALUES[_WLF_RARITIES[_wlf_ri]],
            'role_name':(f'{_WLF_RARITIES[_wlf_ri]} Fish • {_wlf_fish_name}' if _wlf_ri >= 4 else None),
        }


def _wlf_required_roles():
    """All role names /setup should create, no duplicates on re-runs."""
    return list(_WLF_MERCHANTS.values()) + [f['role_name'] for f in _WLF_FISH.values() if f['role_name']]


def _wlf_root():
    # This dict is the same object as advanced_features_data, kept in place
    # by dashboard_runtime._bd_decode; it is included in existing snapshots.
    root = advanced_features_data.setdefault('wildlands_fishing_v1', {})
    return root


def _wlf_server(guild_id):
    s = _wlf_root().setdefault(str(guild_id), {})
    s.setdefault('merchants', {'rod':False,'bait':False})
    s.setdefault('members', {})
    return s


def _wlf_player(guild_id, user_id):
    p = _wlf_server(guild_id)['members'].setdefault(str(user_id), {})
    p.setdefault('areas', ['whispering_woods'])
    p.setdefault('area', 'whispering_woods')
    p.setdefault('rod', 'twig')
    p.setdefault('rod_broken', False)
    p.setdefault('rods', ['twig'])
    p.setdefault('bait', {'normal': 10})
    p.setdefault('fish', {})
    p.setdefault('seen', [])
    p.setdefault('next_gather', 0)
    p.setdefault('next_cast', 0)
    return p


# --- Fishing Collection Book -------------------------------------------------
_WLF_WEIGHT_RANGES_KG = {
    "Common": (0.20, 2.50),
    "Uncommon": (0.50, 5.00),
    "Rare": (1.00, 12.00),
    "Epic": (3.00, 25.00),
    "Legendary": (8.00, 60.00),
    "Mythical": (20.00, 180.00),
}
_WLF_COLLECTION_MILESTONES = (
    (1, "First Cast", "First Catcher"),
    (6, "Local Regular", "Local Legend"),
    (12, "Waters Wanderer", "Waters Wanderer"),
    (18, "Deepwater Hunter", "Deepwater Hunter"),
    (24, "Rarity Seeker", "Rarity Seeker"),
    (30, "Master Angler", "Master Angler"),
    (36, "The Complete Angler", "The Complete Angler"),
)


def _wlf_roll_weight(fish_key):
    fish = _WLF_FISH[fish_key]
    low, high = _WLF_WEIGHT_RANGES_KG[fish["rarity"]]
    return round(_wlf_random.uniform(low, high), 2)


def _wlf_collection_data(player):
    """Return the persisted book and safely seed species known before the upgrade."""
    book = player.setdefault("collection_book", {})
    species = book.setdefault("species", {})
    if not book.get("legacy_seeded"):
        # Old saves tracked discoveries and current inventory, but not lifetime
        # catches or weights. Preserve known species without inventing dates.
        for key in player.get("seen", []):
            if key not in _WLF_FISH:
                continue
            owned = max(0, int(player.get("fish", {}).get(key, 0)))
            species.setdefault(key, {
                "first_discovered_at": None,
                "first_discovery_known": False,
                "catches": owned,
                "biggest_kg": None,
                "biggest_at": None,
            })
        book["legacy_seeded"] = True
    book.setdefault("total_catches", sum(max(0, int(v.get("catches", 0))) for v in species.values()))
    book.setdefault("biggest_catch", None)
    book.setdefault("rarest_catch", None)
    book.setdefault("milestones_claimed", [])
    book.setdefault("badges", [])
    book.setdefault("regional_milestones", [])
    return book


def _wlf_record_catch(guild_id, user_id, fish_key, count=1, *, bait=None, rod=None):
    """Record lifetime catches, weights, first discovery, records and book rewards."""
    if fish_key not in _WLF_FISH:
        return None
    player = _wlf_player(guild_id, user_id)
    book = _wlf_collection_data(player)
    fish = _WLF_FISH[fish_key]
    now = int(_wlf_time.time())
    count = max(1, int(count))
    record = book["species"].get(fish_key)
    is_new = record is None and fish_key not in player.get("seen", [])
    if record is None:
        record = {
            "first_discovered_at": now if is_new else None,
            "first_discovery_known": bool(is_new),
            "catches": 0,
            "biggest_kg": None,
            "biggest_at": None,
        }
        book["species"][fish_key] = record
    if fish_key not in player.setdefault("seen", []):
        player["seen"].append(fish_key)
        is_new = True
        if record.get("first_discovered_at") is None:
            record["first_discovered_at"] = now
            record["first_discovery_known"] = True

    weights = [_wlf_roll_weight(fish_key) for _ in range(count)]
    record["catches"] = max(0, int(record.get("catches", 0))) + count
    book["total_catches"] = max(0, int(book.get("total_catches", 0))) + count
    best_weight = max(weights)
    previous_biggest = record.get("biggest_kg")
    if previous_biggest is None or best_weight > float(previous_biggest):
        record["biggest_kg"] = best_weight
        record["biggest_at"] = now

    biggest = book.get("biggest_catch")
    if biggest is None or best_weight > float(biggest.get("weight_kg", 0)):
        book["biggest_catch"] = {
            "fish_key": fish_key, "weight_kg": best_weight, "caught_at": now,
            "bait": bait, "rod": rod,
        }

    rarity_rank = _WLF_RARITIES.index(fish["rarity"])
    rarest = book.get("rarest_catch")
    old_rank = (_WLF_RARITIES.index(_WLF_FISH[rarest["fish_key"]]["rarity"])
                if rarest and rarest.get("fish_key") in _WLF_FISH else -1)
    if rarest is None or rarity_rank > old_rank or (
        rarity_rank == old_rank and best_weight > float(rarest.get("weight_kg", 0))
    ):
        book["rarest_catch"] = {
            "fish_key": fish_key, "weight_kg": best_weight, "caught_at": now,
            "bait": bait, "rod": rod,
        }

    unique_count = len({key for key in player.get("seen", []) if key in _WLF_FISH})
    milestone_unlocks = []
    for threshold, badge, title in _WLF_COLLECTION_MILESTONES:
        milestone_id = f"species_{threshold}"
        if unique_count >= threshold and milestone_id not in book["milestones_claimed"]:
            book["milestones_claimed"].append(milestone_id)
            if badge not in book["badges"]:
                book["badges"].append(badge)
            player.setdefault("collection_titles", [])
            if title not in player["collection_titles"]:
                player["collection_titles"].append(title)
            milestone_unlocks.append(title)

    regional_unlocks = []
    for area in _WLF_AREAS:
        area_species = [key for key, entry in _WLF_FISH.items() if entry["area"] == area[0]]
        if all(key in player["seen"] for key in area_species):
            milestone_id = f"region_{area[0]}"
            if milestone_id not in book["regional_milestones"]:
                book["regional_milestones"].append(milestone_id)
                badge = f"{area[1]} Keeper"
                if badge not in book["badges"]:
                    book["badges"].append(badge)
                player.setdefault("collection_titles", [])
                regional_title = f"{area[1]} Angler"
                if regional_title not in player["collection_titles"]:
                    player["collection_titles"].append(regional_title)
                regional_unlocks.append(badge)

    return {
        "is_new": is_new,
        "weights": weights,
        "biggest_weight": best_weight,
        "unique_count": unique_count,
        "milestone_unlocks": milestone_unlocks,
        "regional_unlocks": regional_unlocks,
    }


def _wlf_collection_region_lines(player, area):
    book = _wlf_collection_data(player)
    lines = []
    for key, fish in _WLF_FISH.items():
        if fish["area"] != area[0]:
            continue
        record = book["species"].get(key, {})
        discovered = key in player.get("seen", [])
        catches = max(0, int(record.get("catches", 0)))
        biggest = record.get("biggest_kg")
        first = record.get("first_discovered_at")
        if first:
            first_text = _wlf_time.strftime("%d %b %Y", _wlf_time.gmtime(int(first)))
        elif discovered:
            first_text = "Discovered before the book upgrade"
        else:
            first_text = "Not discovered"
        line = (f'{"✅" if discovered else "🔒"} **{fish["name"]}** · {fish["rarity"]}')
        if discovered:
            line += f'\n   Caught: {catches} · Biggest: {f"{float(biggest):.2f} kg" if biggest is not None else "Not recorded"}'
            line += f'\n   First discovery: {first_text}'
        lines.append(line)
    return "\n".join(lines)


class _WLFCollectionBookView(discord.ui.View):
    """One entry point for the book, regional journal and title management."""
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.user_id = user_id
        self.page = "home"
        self.configure()

    async def interaction_check(self, interaction):
        if interaction.user.id != self.user_id or not interaction.guild or interaction.guild.id != self.guild_id:
            await interaction.response.send_message("This collection book belongs to another angler.", ephemeral=True)
            return False
        return True

    def configure(self):
        self.clear_items()
        player = _wlf_player(self.guild_id, self.user_id)
        if self.page == "home":
            options = [
                discord.SelectOption(label="Book overview", value="home", description="View your collection progress"),
                discord.SelectOption(label="Browse fishing journal", value="journal", description="Open the six regional fish lists"),
                discord.SelectOption(label="Manage collection title", value="titles", description="Equip or remove an unlocked title"),
            ]
            select = discord.ui.Select(placeholder="Choose a Fishing Book menu", options=options, row=0)
        elif self.page == "journal":
            options = [discord.SelectOption(label="Back to book menu", value="home")]
            options.extend(
                discord.SelectOption(label=area[1], value=area[0])
                for area in _WLF_AREAS
            )
            select = discord.ui.Select(placeholder="Choose a fishing region", options=options, row=0)
        elif self.page == "titles":
            options = [discord.SelectOption(label="Back to book menu", value="home")]
            if player.get("active_collection_title"):
                options.append(discord.SelectOption(label="Remove equipped title", value="clear_title"))
            options.extend(
                discord.SelectOption(
                    label=title[:100], value=title,
                    description="Currently equipped" if title == player.get("active_collection_title") else "Select to equip"
                )
                for title in player.get("collection_titles", [])[:23]
            )
            select = discord.ui.Select(
                placeholder="Choose a title to equip or remove", options=options, row=0
            )
        else:
            # The regional detail page keeps the region picker available.
            options = [discord.SelectOption(label="Back to book menu", value="home")]
            options.extend(discord.SelectOption(label=area[1], value=area[0]) for area in _WLF_AREAS)
            select = discord.ui.Select(placeholder="Switch fishing region", options=options, row=0)
        select.callback = self.select_page
        self.add_item(select)

    async def select_page(self, interaction):
        choice = interaction.data["values"][0]
        if choice == "home":
            self.page = "home"
        elif choice == "journal":
            self.page = "journal"
        elif choice == "titles":
            self.page = "titles"
        elif self.page == "titles":
            player = _wlf_player(self.guild_id, self.user_id)
            if choice == "clear_title":
                player.pop("active_collection_title", None)
                await bd_save_data()
            elif choice in player.get("collection_titles", []):
                player["active_collection_title"] = choice
                await bd_save_data()
            else:
                return await interaction.response.send_message(
                    "That title is not unlocked in your Fishing Collection Book.", ephemeral=True)
        else:
            if any(area[0] == choice for area in _WLF_AREAS):
                self.page = "journal_region"
                self.region = choice
            else:
                self.page = "journal"
        self.configure()
        await interaction.response.edit_message(embed=self.render(), view=self)

    def render(self):
        player = _wlf_player(self.guild_id, self.user_id)
        book = _wlf_collection_data(player)
        unique = len({key for key in player.get("seen", []) if key in _WLF_FISH})
        total = max(0, int(book.get("total_catches", 0)))
        if self.page == "home":
            biggest = book.get("biggest_catch")
            rarest = book.get("rarest_catch")
            regions_done = sum(
                all(key in player.get("seen", []) for key, fish in _WLF_FISH.items() if fish["area"] == area[0])
                for area in _WLF_AREAS
            )
            biggest_text = (f'**{_WLF_FISH[biggest["fish_key"]]["name"]}** · {biggest["weight_kg"]:.2f} kg'
                            if biggest and biggest.get("fish_key") in _WLF_FISH else "No measured catch yet")
            rarest_text = (f'**{_WLF_FISH[rarest["fish_key"]]["name"]}** · {_WLF_FISH[rarest["fish_key"]]["rarity"]} · {rarest["weight_kg"]:.2f} kg'
                           if rarest and rarest.get("fish_key") in _WLF_FISH else "No rare-catch record yet")
            badges = book.get("badges", [])
            description = (
                f'**Species discovered:** {unique}/36 ({unique / 36 * 100:.1f}%)\n'
                f'**Recorded catches:** {total:,}\n'
                f'**Regions completed:** {regions_done}/6\n\n'
                f'**Personal best:** {biggest_text}\n'
                f'**Rarest catch:** {rarest_text}\n\n'
                f'**Collection badges:** {", ".join(badges[-12:]) if badges else "No badges yet"}\n'
                f'**Equipped title:** {player.get("active_collection_title", "None")}\n'
                f'**Unlocked titles:** {", ".join(player.get("collection_titles", [])[-10:]) or "No titles yet"}'
            )
            embed = _wlf_embed("📖 Fishing Collection Book", description)
            embed.set_footer(text="Use the menu below to browse your journal or manage your collection title.")
            return embed
        if self.page == "journal":
            embed = _wlf_embed(
                "📚 Fishing Journal",
                "Choose one of the six regions from the menu below to browse its fish, discoveries and catch records."
            )
            embed.set_footer(text="Your journal is organised by fishing region.")
            return embed
        if self.page == "titles":
            titles = player.get("collection_titles", [])
            active = player.get("active_collection_title")
            description = (
                f"**Currently equipped:** {active or 'None'}\n\n"
                + ("**Unlocked titles:**\n" + "\n".join(f"🏅 {title}" for title in titles)
                   if titles else "You have not unlocked any collection titles yet. Discover more fish to earn them.")
                + "\n\nChoose a title below to equip it."
            )
            embed = _wlf_embed("🏅 Collection Title Manager", description)
            embed.set_footer(text="Titles are cosmetic and can be changed at any time.")
            return embed

        area = _wlf_area(self.region)
        discovered = sum(1 for key, fish in _WLF_FISH.items()
                         if fish["area"] == area[0] and key in player.get("seen", []))
        catches = sum(int(book["species"].get(key, {}).get("catches", 0))
                      for key, fish in _WLF_FISH.items() if fish["area"] == area[0])
        description = (f'**Regional completion:** {discovered}/6 ({discovered / 6 * 100:.1f}%)\n'
                       f'**Recorded regional catches:** {catches:,}\n\n'
                       + _wlf_collection_region_lines(player, area))
        embed = _wlf_embed(f'🗺️ {area[1]} Collection', description)
        embed.set_footer(text="Choose another region or return to the book menu below.")
        return embed


_WLF_TREASURE_CHEST_TIERS = {
    "common": {"label": "Common", "emoji": "🟫", "weight": 72, "catnip": (100, 250), "bait": "normal"},
    "rare": {"label": "Rare", "emoji": "🟦", "weight": 20, "catnip": (250, 600), "bait": "glow"},
    "epic": {"label": "Epic", "emoji": "🟪", "weight": 7, "catnip": (600, 1200), "bait": "tide"},
    "legendary": {"label": "Legendary", "emoji": "🟨", "weight": 1, "catnip": (1200, 2500), "bait": "moon"},
}
_WLF_TREASURE_COLLECTIBLES = {
    "common": "Old Coin", "rare": "Pearl Fragment",
    "epic": "Ancient Scale", "legendary": "Abyssal Pearl",
}

def _wlf_roll_treasure_chest(guild_id, user_id):
    """Roll a bonus chest on a successful catch; Kraken adds up to five points."""
    chance = 0.01
    pet_fn = globals().get("_collectible_pet_ability")
    pet = pet_fn(guild_id, user_id) if callable(pet_fn) else {}
    if pet.get("ability") == "treasure_hunter":
        chance += float(pet.get("value", 0.0))
    if _wlf_random.random() >= min(0.10, max(0.0, chance)):
        return None
    keys = list(_WLF_TREASURE_CHEST_TIERS)
    tier = _wlf_random.choices(keys, weights=[_WLF_TREASURE_CHEST_TIERS[k]["weight"] for k in keys], k=1)[0]
    chests = _wlf_player(guild_id, user_id).setdefault("treasure_chests", {})
    chests[tier] = int(chests.get(tier, 0)) + 1
    return tier

async def _wlf_open_treasure_chests(guild_id, user_id, tier, quantity=1):
    """Open owned fishing chests with wallet and inventory rollback on save failure."""
    if tier not in _WLF_TREASURE_CHEST_TIERS:
        return False, "Unknown chest tier.", []
    gid, uid = int(guild_id), int(user_id)
    lock = _CINNAMON_SHOP_LOCKS.setdefault((gid, uid), asyncio.Lock())
    async with lock:
        player = _wlf_player(gid, uid)
        chests = player.setdefault("treasure_chests", {})
        owned = max(0, int(chests.get(tier, 0)))
        qty = max(1, min(10, int(quantity)))
        if owned < qty:
            return False, f"You own {owned} {tier.title()} chests; you need {qty}.", []
        before_player = _wlf_copy.deepcopy(player)
        balance_key = (gid, uid)
        had_balance = balance_key in economy_balances
        before_balance = economy_balances.get(balance_key)
        results, total_catnip = [], 0
        for _ in range(qty):
            cfg = _WLF_TREASURE_CHEST_TIERS[tier]
            outcome = _wlf_random.choices(("catnip", "bait", "collectible"), weights=(65, 25, 10), k=1)[0]
            if outcome == "catnip":
                amount = _wlf_random.randint(*cfg["catnip"])
                total_catnip += amount
                results.append(f"🌿 +{amount:,} Catnip")
            elif outcome == "bait":
                amount = _wlf_random.randint(2, 4) if tier == "common" else _wlf_random.randint(1, 3)
                bait_id = cfg["bait"]
                player.setdefault("bait", {})[bait_id] = int(player["bait"].get(bait_id, 0)) + amount
                bait_name = next((b["name"] for b in _WLF_BAIT if b["id"] == bait_id), bait_id.title())
                results.append(f"🪱 {amount}× {bait_name}")
            else:
                collectible = _WLF_TREASURE_COLLECTIBLES[tier]
                items = player.setdefault("treasure_items", {})
                items[collectible] = int(items.get(collectible, 0)) + 1
                results.append(f"💎 {collectible}")
        chests[tier] = owned - qty
        if chests[tier] <= 0:
            chests.pop(tier, None)
        if total_catnip:
            economy_balances[balance_key] = economy_balance(gid, uid) + total_catnip
        try:
            saved = await bd_save_data()
        except Exception:
            saved = False
        if not saved:
            player.clear()
            player.update(before_player)
            if had_balance:
                economy_balances[balance_key] = before_balance
            else:
                economy_balances.pop(balance_key, None)
            return False, "Cinnamon couldn't save the chest opening; your chests and rewards were restored.", []
        return True, f"Opened {qty} {tier.title()} chest(s).", results

def _wlf_area(area_id):
    return next((a for a in _WLF_AREAS if a[0] == area_id), _WLF_AREAS[0])


def _wlf_embed(title, description='', *, interaction=None):
    e = discord.Embed(title=str(title)[:256], description=str(description)[:3900],
                      color=_WLF_COLOR)
    e.set_author(name='🎣 CINNAMON · FISHING')
    if interaction is not None:
        e.set_footer(text=f'{interaction.guild.name} • Rods · Bait · Six regions · /fishing journal')
    else:
        e.set_footer(text='Adventure • Be patient with the fish (Cinnamon is not)')
    return e


def _wlf_story_complete(guild_id, user_id, kind):
    if kind == 'bait':
        return bool(advanced_features_data.get('wildlands_story_v2', {}).get(str(guild_id), {}).get(str(user_id), {}).get('complete'))
    # School Incident will write this completion record when that story is implemented.
    return bool(advanced_features_data.get('school_incident_story_v1', {}).get(str(guild_id), {}).get(str(user_id), {}).get('complete'))


def _wlf_window(guild_id, kind):
    return _wlf_server(guild_id).setdefault('merchant_windows', {}).get(kind, {})


def _wlf_active(guild_id, kind):
    """Both fishing merchants are permanent public shops."""
    return True


def _wlf_merchant_open(guild_id, kind, user_id=None):
    """Shop access is public and never depends on story completion."""
    return True

def _wlf_channel(guild, kind):
    raw = _wlf_window(guild.id, kind)
    saved_id = raw.get('channel_id')
    ch = guild.get_channel(int(saved_id)) if saved_id else None
    return ch or discord.utils.get(guild.text_channels, name=_WLF_SHOP_NAMES[kind])


async def _wlf_ensure_role(guild, name):
    role = discord.utils.get(guild.roles, name=name)
    if role:
        return role
    if not (guild.me and guild.me.guild_permissions.manage_roles):
        raise PermissionError('Cinnamon needs Manage Roles to create merchant and treasure roles.')
    return await guild.create_role(name=name, reason='Cinnamon Adventures shop access')


async def _wlf_refresh_channel(guild, kind):
    """Create or repair a merchant channel and keep it visible to everyone."""
    if not (guild.me and guild.me.guild_permissions.manage_channels):
        raise PermissionError('Cinnamon needs Manage Channels to create public fishing shops.')
    channel = _wlf_channel(guild, kind)
    if channel is None:
        channel = await guild.create_text_channel(
            _WLF_SHOP_NAMES[kind],
            topic='Cinnamon Fishing: permanent public merchant shop.',
            overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=True)},
            reason='Create permanent public fishing merchant')
    everyone = channel.overwrites_for(guild.default_role)
    if everyone.view_channel is not True:
        everyone.view_channel = True
        await channel.set_permissions(
            guild.default_role, overwrite=everyone,
            reason='Keep fishing merchant permanently public')
    window = _wlf_window(guild.id, kind)
    window.update({'manual_public': True, 'ends_at': 0, 'finder_id': None, 'closed_notice': True})
    window['channel_id'] = channel.id
    return channel

async def _wlf_award_story_access(interaction, kind='bait', guild_id=None):
    """Grant permanent access only to the merchant unlocked by this story (server or DM interaction)."""
    guild = interaction.guild or (bot.get_guild(int(guild_id)) if guild_id else None)
    member = interaction.user
    try:
        channel = await _wlf_refresh_channel(guild, kind)
        await channel.set_permissions(member, view_channel=True, send_messages=True,
                                     reason=f'Completed story unlocking {kind} merchant')
    except (discord.HTTPException, PermissionError, AttributeError) as exc:
        return '\n⚠️ Story completion was saved, but Cinnamon could not grant permanent shop access. Ask an admin to check Manage Channels: ' + str(exc)[:300]
    return f'\n🏅 You now have **permanent access to the Fishing {kind.title()} Merchant**!'


class _WLFShopPanel(discord.ui.View):
    def __init__(self, kind):
        super().__init__(timeout=None)
        self.kind = kind
        button = discord.ui.Button(label='Browse & buy ' + ('rods' if kind == 'rod' else 'bait'),
                                   style=discord.ButtonStyle.success,
                                   custom_id=f'cinnamon:adventure:merchant:{kind}:shop')
        button.callback = self.shop
        self.add_item(button)

    async def shop(self, interaction):
        if not interaction.guild or not _wlf_merchant_open(interaction.guild.id, self.kind, interaction.user.id):
            return await interaction.response.send_message('🐈 This shop is closed! Find the merchant again, or finish the story for permanent access.', ephemeral=True)
        view = _WLFCatalog(interaction.user.id, 'rod' if self.kind == 'rod' else 'bait', interaction.guild.id)
        await interaction.response.send_message(embed=view.render(), view=view, ephemeral=True)


async def _wlf_purchase(interaction, kind, item, quantity=1):
    """One purchase path for slash commands, catalog buttons, and shop buttons.

    Merchant access is permanent and purchases have no finder commission.
    """
    if not interaction.guild:
        return 'Use this in a server.'
    g, u = interaction.guild.id, interaction.user.id
    lock = _WLF_PURCHASE_LOCKS.setdefault(g, asyncio.Lock())
    async with lock:
        p = _wlf_player(g, u)
        if kind == 'rod':
            if item['id'] in p['rods']:
                p['rod'] = item['id']
                await bd_save_data()
                return f'🎣 Equipped **{item["name"]}** (already owned).'
            quantity = 1
        cost = _cm_price(g, u, item['id'], item['price']) * quantity
        balance = economy_balance(g, u)
        if balance < cost:
            return f'🌿 **{item["name"]}** costs {cost:,} Catnip; you have {balance:,}.'
        economy_balances[(g,u)] = balance - cost
        if kind == 'rod':
            p['rods'].append(item['id'])
            p['rod'] = item['id']
        else:
            p['bait'][item['id']] = int(p['bait'].get(item['id'],0)) + quantity
        await bd_save_data()
        try:
            await economy_log(g, title='🛒 Fishing merchant purchase', fields=[
                ('Member ID', u), ('Item', item['name']), ('Quantity', quantity),
                ('Cost', cost), ('Balance after', economy_balances[(g,u)])])
        except Exception:
            log.exception('Fishing purchase saved but economy log failed')
        text = f'✅ Purchased **{quantity} × {item["name"]}** for **{cost:,} Catnip**.'
        await _cp_react(interaction.guild, interaction.user, interaction.channel, "big_purchase", value=cost)
        return text

def _wlf_npc_role(guild, name):
    return discord.utils.get(guild.roles, name=name)


async def _wlf_award_rare_role(interaction, fish):
    name = fish.get('role_name')
    if not name:
        return ''
    guild = interaction.guild
    role = _wlf_npc_role(guild, name)
    member = interaction.user
    if role is None:
        return f'\n⚠️ Role **{name}** missing. Ask an admin to run `/setup`.'
    if not getattr(guild.me.guild_permissions, 'manage_roles', False):
        return '\n⚠️ Catch recorded, but Cinnamon needs **Manage Roles** to award its title.'
    if role in member.roles:
        return ''
    if role >= guild.me.top_role:
        return '\n⚠️ Catch recorded, but move Cinnamon’s role above the fish title.'
    try:
        await member.add_roles(role, reason='Cinnamon Adventures fish catch')
        return f'\n🏅 New title unlocked: {role.mention}!'
    except discord.HTTPException:
        log.exception('Could not award Adventure fish title %s', name)
        return f'\n⚠️ Could not assign **{name}** yet. Catch saved.'


def _wlf_roll(rarity_bonus):
    # Weighted rare uplift without allowing chance weights to go negative.
    weights = list(_WLF_CHANCES)
    bonus = min(5, max(-1.5, float(rarity_bonus)))
    shift = bonus * 3.0
    weights[0] -= shift
    weights[2] += shift * .25
    weights[3] += shift * .33
    weights[4] += shift * .29
    weights[5] += shift * .13
    return _wlf_random.choices(range(6), weights=weights, k=1)[0]


async def _wlf_attempt_merchant(guild, *, finder=None, announce_channel=None, chance=.12):
    """Compatibility no-op: merchants no longer require discovery or commissions."""
    return ''

@bot.listen('on_ready')
async def _wlf_shop_ready():
    if not getattr(bot, '_wlf_persistent_views_added', False):
        for kind in _WLF_MERCHANTS:
            bot.add_view(_WLFShopPanel(kind))
        bot._wlf_persistent_views_added = True
    # Create or repair both permanent public shops on startup.
    for guild in bot.guilds:
        for kind in _WLF_MERCHANTS:
            try:
                await _wlf_refresh_channel(guild, kind)
            except (discord.HTTPException, PermissionError) as exc:
                log.warning('Fishing merchant setup failed (%s/%s): %s', guild.id, kind, exc)
        try:
            await bd_save_data()
        except Exception:
            log.exception('Could not persist permanent fishing merchant settings')



@cinnamon_adventure_group.command(name="fish-leaderboard", description="Rank server anglers by fish caught")
@app_commands.guild_only()
async def adventure_fish_leaderboard(interaction: discord.Interaction):
    members = _wlf_server(interaction.guild.id).get("members", {})
    totals = []
    for uid, record in members.items():
        fish = record.get("fish", {}) if isinstance(record, dict) else {}
        caught = sum(max(0, int(amount)) for amount in fish.values())
        if caught:
            totals.append((int(uid), caught, len([k for k,v in fish.items() if int(v)>0])))
    totals.sort(key=lambda row: (row[1], row[2]), reverse=True)
    lines = []
    for rank, (uid, caught, species) in enumerate(totals[:10], start=1):
        member = interaction.guild.get_member(uid)
        label = member.display_name if member else f"Member {uid}"
        lines.append(f"**{rank}.** {discord.utils.escape_markdown(label)} — **{caught:,}** fish · {species} species")
    embed = _wlf_embed("🏆 Server Anglers", "\n".join(lines) if lines else
                       "No catches yet. Be the first to cast a line!")
    embed.set_footer(text="Cinnamon Fishing • All-time catches")
    await interaction.response.send_message(embed=embed, ephemeral=True,
                                          allowed_mentions=discord.AllowedMentions.none())

@cinnamon_adventure_group.command(name='rods', description='Browse fishing rods and their stats')
@app_commands.guild_only()
async def adventure_rod_catalog(interaction: discord.Interaction):
    view = _WLFCatalog(interaction.user.id, 'rod', interaction.guild.id)
    await interaction.response.send_message(embed=view.render(), view=view)


@cinnamon_adventure_group.command(name='bait', description='Browse fishing bait and their prices')
@app_commands.guild_only()
async def adventure_bait_catalog(interaction: discord.Interaction):
    view = _WLFCatalog(interaction.user.id, 'bait', interaction.guild.id)
    await interaction.response.send_message(embed=view.render(), view=view)


_wlf_group = app_commands.Group(name='fishing', description='Cinnamon Adventures fishing game')


@_wlf_group.command(name="merchant-access", description="Staff: repair a permanent public fishing merchant")
@app_commands.choices(
    merchant=[app_commands.Choice(name="Fishing Rod Merchant", value="rod"),
              app_commands.Choice(name="Fishing Bait Merchant", value="bait")],
    access=[app_commands.Choice(name="Permanently public", value="public")])
@app_commands.guild_only()
async def fishing_merchant_access(interaction: discord.Interaction,
                                  merchant: app_commands.Choice[str],
                                  access: app_commands.Choice[str], announce: bool = False):
    perms = interaction.user.guild_permissions
    if not perms.administrator:
        return await interaction.response.send_message("🐈 Only server Administrators can repair merchant channels.", ephemeral=True)
    kind = merchant.value
    if kind not in _WLF_MERCHANTS or access.value != "public":
        return await interaction.response.send_message("Both fishing merchants must remain public.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    try:
        channel = await _wlf_refresh_channel(interaction.guild, kind)
        await bd_save_data()
    except (discord.HTTPException, PermissionError, AttributeError) as exc:
        return await interaction.followup.send(f"❌ Could not repair the public merchant channel: {str(exc)[:300]}", ephemeral=True)
    await send_log(interaction.guild.id, title="🏪 Fishing merchant channel repaired", category="stuff",
                   fields=[("Member", f"{interaction.user} ({interaction.user.id})"),
                           ("Merchant", _WLF_MERCHANTS[kind]), ("Access", "Permanently public"),
                           ("Channel", channel.mention)])
    if announce:
        await channel.send(f"🐈 **{_WLF_MERCHANTS[kind]}** is available to everyone: {channel.mention}.")
    await interaction.followup.send(f"✅ {merchant.name} is permanently public. {channel.mention}", ephemeral=True)

@_wlf_group.command(name='start', description='Get your starter rod and 10 bait; see how fishing works')
@app_commands.guild_only()
async def fishing_start(interaction: discord.Interaction):
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    await bd_save_data()
    e = _wlf_embed('🎣 Welcome to Cinnamon Fishing',
        '**Starter gear:** Woodland Rod + 10 Normal Bait\n'
        f'**Location:** {_wlf_area(p["area"])[1]}\n\n'
        'Use `/fishing cast` to catch fish, `/adventure gather` to discover new fishing areas, '
        '`/fishing book` to view discoveries, `/fishing sell` for Catnip, and `/fishing travel` to change areas. '
        'Gather permanently unlocks new areas at a 12% chance.', interaction=interaction)
    await interaction.response.send_message(embed=e, ephemeral=True)


# This legacy reel helper is unregistered; its inventory checks have no cooldown.
# Showing a cast panel does not spend bait; timed-out views cannot waste items.
_WLF_CAST_LOCKS = {}


class _WLFReelView(discord.ui.View):
    def __init__(self, guild_id, owner_id):
        super().__init__(timeout=180)
        self.guild_id, self.owner_id = guild_id, owner_id
        self.used = False
        self.bait_id = None
        self.refresh_bait()

    def refresh_bait(self):
        self.clear_items()
        p = _wlf_player(self.guild_id, self.owner_id)
        available = [b for b in _WLF_BAIT if int(p["bait"].get(b["id"], 0)) > 0]
        if not available:
            return
        if self.bait_id not in {b["id"] for b in available}:
            self.bait_id = available[0]["id"]  # default to cheapest bait, not most expensive.
        options = [
            discord.SelectOption(label=b["name"][:100], value=b["id"],
                description=f'{int(p["bait"][b["id"]])} owned • Luck +{b["bonus"]:.1f}',
                default=b["id"] == self.bait_id)
            for b in available
        ]
        picker = discord.ui.Select(placeholder="Choose which bait to use",
                                  options=options, row=0)
        async def selected(interaction):
            self.bait_id = picker.values[0]
            self.refresh_bait()
            await interaction.response.edit_message(embed=self.render(), view=self)
        picker.callback = selected
        self.add_item(picker)
        for label, emoji, technique, style in [
            ("Reel gently", "🍃", "gentle", discord.ButtonStyle.secondary),
            ("Keep steady", "🎣", "steady", discord.ButtonStyle.primary),
            ("YANK!", "⚡", "yank", discord.ButtonStyle.secondary),
        ]:
            button = discord.ui.Button(label=label, emoji=emoji, style=style, row=1)
            async def reel(interaction, chosen=technique):
                await self.finish(interaction, chosen)
            button.callback = reel
            self.add_item(button)

    def render(self):
        p = _wlf_player(self.guild_id, self.owner_id)
        rod = next((r for r in _WLF_RODS if r["id"] == p["rod"]), _WLF_RODS[0])
        bait = next((b for b in _WLF_BAIT if b["id"] == self.bait_id), _WLF_BAIT[0])
        mood = _cm_tier(self.guild_id)
        details = (f'**🗺️ Water:** {_wlf_area(p["area"])[1]}\n'
                   f'**🎣 Rod:** {rod["name"]} (+{rod["bonus"]:.1f} luck)\n'
                   f'**🪱 Bait:** {bait["name"]} × {p["bait"].get(bait["id"],0)}\n'
                   f'**🐈 Cinnamon:** {mood.title()} — fishing luck {"boosted" if mood=="delighted" else "reduced" if mood=="grumpy" else "normal"}\n'
                   f'**📓 Journal:** {len(p["seen"])}/{len(_WLF_FISH)} species\n\n'
                   'A ripple appears! Choose your bait, then decide how to reel. '
                   '**Your choice changes Cinnamon’s reaction, not the fish’s rarity.** '
                   'No bait is spent until you reel.')
        return _wlf_embed("🎣 A Suspicious Bite!", details)

    async def interaction_check(self, interaction):
        if not interaction.guild or interaction.guild.id != self.guild_id or interaction.user.id != self.owner_id:
            await interaction.response.send_message("🐈 This fishing rod belongs to someone else! Use /fishing cast.", ephemeral=True)
            return False
        return True

    async def finish(self, interaction, technique):
        if self.used:
            return await interaction.response.send_message("🐈 Already reeled in! Start a fresh cast.", ephemeral=True)
        # A role grant or Upstash save may exceed the Discord interaction ACK window.
        await interaction.response.defer()
        key = (self.guild_id, self.owner_id)
        lock = _WLF_CAST_LOCKS.setdefault(key, asyncio.Lock())
        async with lock:
            p = _wlf_player(self.guild_id, self.owner_id)
            if int(p["bait"].get(self.bait_id, 0)) < 1:
                self.refresh_bait()
                return await interaction.edit_original_response(
                    embed=self.render(), view=self)
            self.used = True  # set before persistence so repeated button clicks cannot duplicate fish.
            for child in self.children:
                child.disabled = True
            # Roll exactly once AFTER verifying permissions and inventory.
            bait = next(b for b in _WLF_BAIT if b["id"] == self.bait_id)
            rod = next((r for r in _WLF_RODS if r["id"] == p["rod"]), _WLF_RODS[0])
            idx = _wlf_roll(rod["bonus"] + bait["bonus"] + _cm_fishing_bonus(self.guild_id))
            fish_key = f'{p["area"]}:{idx}'
            fish = _WLF_FISH[fish_key]
            p["bait"][self.bait_id] -= 1
            p["fish"][fish_key] = int(p["fish"].get(fish_key, 0)) + 1
            chest_tier = _wlf_roll_treasure_chest(self.guild_id, self.owner_id)
            new = fish_key not in p["seen"]
            if new:
                p["seen"].append(fish_key)
            await bd_save_data()

        extra = await _wlf_award_rare_role(interaction, fish)
        quips = {
            "gentle": "🍃 *Cinnamon whispers* Quietly! The fish might be royalty.",
            "steady": "🎣 *Cinnamon nods* Professional. Suspiciously professional.",
            "yank": "⚡ *Cinnamon crashes into the tackle box* THIS WAS A STRATEGY?!",
        }
        desc = (f'**🐟 {fish["name"]}**\n**Rarity:** {fish["rarity"]}\n'
                f'**Value:** {fish["value"]:,} Catnip · **Owned:** {p["fish"][fish_key]}\n'
                f'**Region:** {_wlf_area(p["area"])[1]}\n'
                f'**Gear:** {rod["name"]} · {bait["name"]}\n\n'
                f'{quips.get(technique, quips["steady"])}' +
                ('\n📖 **NEW JOURNAL ENTRY!**' if new else '') +
                (f"\n🎁 **{_WLF_TREASURE_CHEST_TIERS[chest_tier]['label']} Treasure Chest discovered!** Use /fishing chests to view it." if chest_tier else '') + extra)
        self.stop()
        await interaction.edit_original_response(embed=_wlf_embed("🏆 Fishing Catch!", desc, interaction=interaction), view=None)
        if fish["rarity"] in ("Legendary", "Mythical"):
            try:
                await _cp_good_event(interaction.guild, interaction.user, "Rare Adventure fish caught", points=2)
                await _cp_react(interaction.guild, interaction.user, interaction.channel, "rare_fish", detail=fish["name"])
            except Exception:
                log.exception("Optional rare-fish reaction could not be posted")


async def fishing_cast(interaction: discord.Interaction):
    gid, uid = interaction.guild.id, interaction.user.id
    p = _wlf_player(gid, uid)
    if p["area"] not in p["areas"]:
        p["area"] = "whispering_woods"
    if not any(int(p["bait"].get(b["id"], 0)) for b in _WLF_BAIT):
        return await interaction.response.send_message(
            '🐟 Out of bait! Gather with /adventure gather or buy some in /fishing buy-bait.',
            ephemeral=True)
    view = _WLFReelView(gid, uid)
    await interaction.response.send_message(embed=view.render(), view=view, ephemeral=True)


@_wlf_group.command(name='locations', description='Show discovered and locked fishing locations')
@app_commands.guild_only()
async def fishing_locations(interaction: discord.Interaction):
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    lines = [f'{"✅" if a[0] in p["areas"] else "🔒"} **{a[1]}**'
             + (' • Current' if a[0] == p['area'] else '') for a in _WLF_AREAS]
    await interaction.response.send_message(embed=_wlf_embed('🗺️ Your Fishing Areas',
        '\n'.join(lines) + '\n\nExplore using `/adventure gather` to unlock new fishing spots permanently.', interaction=interaction), ephemeral=True)


async def _wlf_area_autocomplete(interaction: discord.Interaction, current: str):
    p = _wlf_player(interaction.guild.id, interaction.user.id) if interaction.guild else {'areas': []}
    return [app_commands.Choice(name=a[1], value=a[0]) for a in _WLF_AREAS
            if a[0] in p['areas'] and (current.lower() in a[1].lower() or current.lower() in a[0])][:25]


@_wlf_group.command(name='travel', description='Travel to a discovered fishing location')
@app_commands.autocomplete(location=_wlf_area_autocomplete)
@app_commands.guild_only()
async def fishing_travel(interaction: discord.Interaction, location: str):
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    area = next((a for a in _WLF_AREAS if a[0] == location or a[1].casefold() == location.casefold()), None)
    if not area:
        return await interaction.response.send_message('🐾 Location unknown. Use `/fishing locations`.', ephemeral=True)
    if area[0] not in p['areas']:
        return await interaction.response.send_message('🔒 Discover this area with `/adventure gather` before travelling.', ephemeral=True)
    p['area'] = area[0]
    await bd_save_data()
    await interaction.response.send_message(embed=_wlf_embed('🗺️ Fishing Location Updated', f'Now fishing at **{area[1]}**! Each area has its own six fish.', interaction=interaction))


@_wlf_group.command(name='book', description='Open your Fishing Collection Book and its menus')
@app_commands.guild_only()
async def fishing_collection_book(interaction: discord.Interaction):
    player = _wlf_player(interaction.guild.id, interaction.user.id)
    _wlf_collection_data(player)
    view = _WLFCollectionBookView(interaction.guild.id, interaction.user.id)
    await interaction.response.send_message(embed=view.render(), view=view, ephemeral=True)


@_wlf_group.command(name='inventory', description='View your caught fish and bait')
@app_commands.guild_only()
async def fishing_inventory(interaction: discord.Interaction):
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    caught = [(key, int(n)) for key, n in p['fish'].items() if int(n) > 0 and key in _WLF_FISH]
    caught.sort(key=lambda x:(_WLF_FISH[x[0]]['value'], x[0]), reverse=True)
    lines = [f'{_WLF_FISH[k]["name"]} × **{n}** ({_WLF_FISH[k]["rarity"]})' for k, n in caught]
    if len(lines) > 20:
        lines = lines[:20] + [f'…and {len(caught)-20} more types']
    bait_text = ', '.join(f'{b["name"]} ×{p["bait"].get(b["id"], 0)}' for b in _WLF_BAIT)
    e = _wlf_embed('🎒 Fishing Backpack', '\n'.join(lines) or 'No fish caught yet.', interaction=interaction)
    e.add_field(name='Rod', value=next((r['name'] for r in _WLF_RODS if r['id'] == p['rod']), 'Woodland Rod'), inline=False)
    e.add_field(name='Bait', value=bait_text, inline=False)
    await interaction.response.send_message(embed=e, ephemeral=True)


@_wlf_group.command(name='merchants', description='View the two permanent public fishing merchants')
@app_commands.guild_only()
async def fishing_merchants(interaction: discord.Interaction):
    guild = interaction.guild
    lines = []
    for kind, name in _WLF_MERCHANTS.items():
        channel = _wlf_channel(guild, kind)
        lines.append(f'🏪 **{name}** — permanently open to everyone • ' +
                     (channel.mention if channel else 'Channel will be created when Cinnamon has Manage Channels.'))
    await interaction.response.send_message(
        embed=_wlf_embed('🏪 Fishing Merchants', '\n'.join(lines) +
                         '\n\nBoth shops are always available. No discovery or story completion is required.',
                         interaction=interaction), ephemeral=True)

async def _wlf_rod_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=r['name'], value=r['id']) for r in _WLF_RODS if current.casefold() in r['name'].casefold() or current.casefold() in r['id']][:25]


async def _wlf_bait_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=b['name'], value=b['id']) for b in _WLF_BAIT if current.casefold() in b['name'].casefold() or current.casefold() in b['id']][:25]


@_wlf_group.command(name='buy-rod', description='Buy a fishing rod from the permanent public merchant')
@app_commands.autocomplete(rod=_wlf_rod_autocomplete)
@app_commands.guild_only()
async def fishing_buy_rod(interaction: discord.Interaction, rod: str):
    item=next((r for r in _WLF_RODS if r['id']==rod or r['name'].casefold()==rod.casefold()),None)
    if not item:
        return await interaction.response.send_message('Unknown rod; use `/adventure rods`.',ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    message=await _wlf_purchase(interaction,'rod',item)
    await interaction.followup.send(message,ephemeral=True)


@_wlf_group.command(name='equip', description='Equip a purchased rod by searchable name')
@app_commands.autocomplete(rod=_wlf_rod_autocomplete)
@app_commands.guild_only()
async def fishing_equip(interaction: discord.Interaction, rod: str):
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    item = next((r for r in _WLF_RODS if r['id'] == rod or r['name'].casefold() == rod.casefold()), None)
    if not item or item['id'] not in p['rods']:
        return await interaction.response.send_message('🐾 That rod is not in your collection. Visit the Rod Merchant.', ephemeral=True)
    p['rod'] = item['id']
    await bd_save_data()
    await interaction.response.send_message(f'🎣 Equipped **{item["name"]}**!', ephemeral=True)


@_wlf_group.command(name='buy-bait', description='Buy bait from the permanent public merchant')
@app_commands.autocomplete(bait=_wlf_bait_autocomplete)
@app_commands.guild_only()
async def fishing_buy_bait(interaction: discord.Interaction, bait: str, quantity: app_commands.Range[int,1,100]=10):
    item=next((b for b in _WLF_BAIT if b['id']==bait or b['name'].casefold()==bait.casefold()),None)
    if not item:
        return await interaction.response.send_message('Unknown bait; use `/adventure bait`.',ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    message=await _wlf_purchase(interaction,'bait',item,quantity)
    await interaction.followup.send(message,ephemeral=True)


async def _wlf_fish_autocomplete(interaction: discord.Interaction, current: str):
    if not interaction.guild:
        return []
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    return [app_commands.Choice(name=f['name'][:100], value=k) for k,f in _WLF_FISH.items()
            if int(p['fish'].get(k, 0)) > 0 and (current.casefold() in f['name'].casefold() or current.casefold() in k)][:25]


@_wlf_group.command(name='sell', description='Sell a named fish to earn Catnip')
@app_commands.autocomplete(fish=_wlf_fish_autocomplete)
@app_commands.guild_only()
async def fishing_sell(interaction: discord.Interaction, fish: str, quantity: app_commands.Range[int,1,100] = 1):
    g,u = interaction.guild.id, interaction.user.id
    p = _wlf_player(g,u)
    key = next((k for k,f in _WLF_FISH.items() if k == fish or f['name'].casefold() == fish.casefold()), None)
    if key is None:
        return await interaction.response.send_message('🐾 Fish not found; choose one from autocomplete.', ephemeral=True)
    owned = int(p['fish'].get(key, 0))
    if owned < quantity:
        return await interaction.response.send_message(f'🐟 You have **{owned}× {_WLF_FISH[key]["name"]}**; cannot sell {quantity}.', ephemeral=True)
    pet_fn = globals().get("_collectible_pet_ability")
    pet = pet_fn(g,u) if callable(pet_fn) else {}
    sale_quantity = quantity
    returned = 0
    if pet.get("ability") == "penguin":
        # Independent return roll for every fish in the requested sale.
        returned = sum(1 for _ in range(quantity) if random.random() < float(pet.get("secondary_value", 0.0)))
        sale_quantity -= returned
    payout = sale_quantity * _WLF_FISH[key]['value']
    if pet.get("ability") == "fish_sale":
        payout = int(payout * (1.0 + float(pet.get("value", 0.0))))
    elif pet.get("ability") == "all_rewards":
        bonus_fn = globals().get("collectible_pet_catnip_bonus")
        if callable(bonus_fn):
            payout = bonus_fn(g, u, payout)
    p['fish'][key] = owned - sale_quantity
    before = economy_balance(g,u)
    economy_balances[(g,u)] = before + payout
    await bd_save_data()
    await economy_log(g, title='🐟 Adventure fish sold', fields=[('Member ID', u), ('Fish', _WLF_FISH[key]['name']), ('Quantity sold', sale_quantity), ('Quantity returned', returned), ('Catnip earned', payout), ('Balance before', before), ('Balance after', economy_balances[(g,u)])])
    await interaction.response.send_message(f'🌿 Sold **{sale_quantity} × {_WLF_FISH[key]["name"]}** for **{payout:,} Catnip**. {returned} fish returned to your inventory. New balance: **{economy_balances[(g,u)]:,}**.', ephemeral=True)


class _WLFRarity(discord.ui.Select):
    def __init__(self, parent):
        self.parent_catalog = parent
        options = [discord.SelectOption(label='All rarities',value='all')] + [discord.SelectOption(label=r, value=r) for r in _WLF_RARITIES]
        super().__init__(placeholder='Filter fish by rarity', options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        self.parent_catalog.rarity = self.values[0]
        self.parent_catalog.index = 0
        await interaction.response.edit_message(embed=self.parent_catalog.render(), view=self.parent_catalog)


class _WLFCatalog(discord.ui.View):
    def __init__(self, user_id, kind, guild_id):
        super().__init__(timeout=180)
        self.user_id = user_id
        self.kind = kind
        self.guild_id = guild_id
        self.index = 0
        self.rarity = 'all'
        if kind == 'fish':
            self.add_item(_WLFRarity(self))
        self._update_buy_state()

    def entries(self):
        if self.kind == 'fish':
            return [(k,f) for k,f in _WLF_FISH.items() if self.rarity == 'all' or f['rarity'] == self.rarity]
        return [(i['id'], i) for i in (_WLF_RODS if self.kind == 'rod' else _WLF_BAIT)]

    def _update_buy_state(self):
        self.buy_item.disabled = (self.kind == 'fish')
        self.buy_item.label = 'Buy rod' if self.kind == 'rod' else 'Buy 10 bait'

    async def interaction_check(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message('🐾 This browser belongs to someone else; run the command yourself.', ephemeral=True)
            return False
        return True

    def render(self):
        items = self.entries()
        self.index %= len(items)
        key, item = items[self.index]
        if self.kind == 'fish':
            text = f'**Rarity:** {item["rarity"]}\n**Home:** {_wlf_area(item["area"])[1]}\n**Sell value:** {item["value"]:,} Catnip\n'
            if item['role_name']:
                text += f'**Title:** {item["role_name"]}\n'
            text += '\nEach area has six exclusive fish. Use `/fishing cast` to discover them.'
            title = '🐟 ' + item['name']
        elif self.kind == 'rod':
            text = f'**Price:** {_cm_price(self.guild_id, self.user_id, item["id"], item["price"]):,} Catnip\n**Rarity boost:** +{item["bonus"]:.1f}\n\n{item["description"]}'
            title = '🎣 ' + item['name']
        else:
            text = f'**Price:** {_cm_price(self.guild_id, self.user_id, item["id"], item["price"]):,} Catnip each\n**Rarity boost:** +{item["bonus"]:.1f}\n\n{item["description"]}'
            title = '🪱 ' + item['name']
        e = _wlf_embed(title, text)
        e.set_footer(text=f'Cinnamon Adventures • {self.index+1}/{len(items)} • {self.rarity if self.kind == "fish" else self.kind.title()}')
        # Cutout filenames in the Runway import are anonymous: never show a
        # random fish/rod/bait image as if its identity were confirmed.
        return e

    @discord.ui.button(label='◀ Previous', style=discord.ButtonStyle.secondary, row=1)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.index = (self.index-1) % len(self.entries())
        await interaction.response.edit_message(embed=self.render(), view=self)

    @discord.ui.button(label='Buy 10 bait', style=discord.ButtonStyle.success, row=1)
    async def buy_item(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.kind == 'fish':
            return await interaction.response.send_message('🐟 Browse the collection here; catch fish with `/fishing cast`.',ephemeral=True)
        _,item=self.entries()[self.index]
        await interaction.response.defer(ephemeral=True)
        message=await _wlf_purchase(interaction, 'rod' if self.kind=='rod' else 'bait', item,
                                     1 if self.kind=='rod' else 10)
        await interaction.followup.send(message,ephemeral=True)


    @discord.ui.button(label='Next ▶', style=discord.ButtonStyle.primary, row=1)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.index = (self.index+1) % len(self.entries())
        await interaction.response.edit_message(embed=self.render(), view=self)


@_wlf_group.command(name='setup-roles', description='Admin: create or repair all Fishing Merchant and rare fish roles')
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def fishing_setup_roles(interaction: discord.Interaction):
    guild = interaction.guild
    if not (guild.me and guild.me.guild_permissions.manage_roles):
        return await interaction.response.send_message(
            '⚠️ Cinnamon needs **Manage Roles** to create fishing titles. '
            'Give her the permission and run this again.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    created, failed = [], []
    existing = {r.name for r in guild.roles if not r.managed}
    for name in _wlf_required_roles():
        if name in existing:
            continue
        try:
            await guild.create_role(name=name, reason='Cinnamon Adventures fishing role setup')
            existing.add(name)
            created.append(name)
        except discord.HTTPException as exc:
            failed.append(name)
            log.warning('Adventure role %s creation failed: %s', name, exc)
    await interaction.followup.send(
        embed=_wlf_embed('🏷️ Adventure Roles',
            f'**Ready:** {len(_wlf_required_roles()) - len(failed)}/{len(_wlf_required_roles())}\n'
            f'**Newly created:** {len(created)}\n'
            f'**Failed:** {", ".join(failed) if failed else "None"}\n\n'
            'Rare fish titles are granted automatically when someone catches '
            'the matching Legendary or Mythical fish. Cinnamon’s role must '
            'be above these roles to award them.', interaction=interaction), ephemeral=True)


# Only one /fishing slash group. /adventure subgroup commands are appended to
# the already registered /adventure group and will be synced on next startup.
@_wlf_group.command(name="chests", description="View treasure chests found while fishing")
@app_commands.guild_only()
async def fishing_chests(interaction: discord.Interaction):
    player = _wlf_player(interaction.guild.id, interaction.user.id)
    chests = player.get("treasure_chests", {})
    lines = [f"{cfg['emoji']} **{cfg['label']}**: {int(chests.get(key, 0))}"
             for key, cfg in _WLF_TREASURE_CHEST_TIERS.items()]
    items = player.get("treasure_items", {})
    if items:
        lines.append("\n**Treasure collection**")
        lines.extend(f"💎 {name} ×{int(count)}" for name, count in sorted(items.items()) if int(count) > 0)
    await interaction.response.send_message(
        embed=_wlf_embed("🧰 Fishing Treasure Chests", "\n".join(lines) +
                         "\n\nCatch fish for a chance to discover bonus chests. Use /fishing open-chest to open them."),
        ephemeral=True)

@_wlf_group.command(name="open-chest", description="Open one or more fishing treasure chests")
@app_commands.guild_only()
@app_commands.choices(tier=[
    app_commands.Choice(name="Common", value="common"),
    app_commands.Choice(name="Rare", value="rare"),
    app_commands.Choice(name="Epic", value="epic"),
    app_commands.Choice(name="Legendary", value="legendary"),
])
async def fishing_open_chest(interaction: discord.Interaction, tier: str, quantity: app_commands.Range[int, 1, 10] = 1):
    await interaction.response.defer(ephemeral=True)
    ok, message, rewards = await _wlf_open_treasure_chests(interaction.guild.id, interaction.user.id, tier, quantity)
    if not ok:
        return await interaction.followup.send(message, ephemeral=True)
    await interaction.followup.send(
        embed=_wlf_embed("🎁 Treasure Chest Opened", message + "\n\n" + "\n".join(rewards)),
        ephemeral=True)


bot.tree.add_command(_wlf_group)

# /craft is a command group; repair_rod is its subcommand (not a separate root).
_craft_group = discord.app_commands.Group(name="craft", description="Craft and repair Cinnamon gear")

@_craft_group.command(name="repair_rod", description="Repair a snapped fishing rod using Fishing String")
async def _craft_repair_rod(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("Use this in a server.", ephemeral=True)
    p = _wlf_player(interaction.guild.id, interaction.user.id)
    if not p.get("rod_broken", False):
        return await interaction.response.send_message("Your fishing rod is already in working condition. 🎣", ephemeral=True)
    inv = economy_inventory_for(interaction.guild.id, interaction.user.id)
    if int(inv.get("fishing_string", 0)) < 1:
        return await interaction.response.send_message(
            "You need **1 Fishing String**. Buy it from the shop, then run /craft repair_rod.",
            ephemeral=True)
    inv["fishing_string"] = int(inv["fishing_string"]) - 1
    if inv["fishing_string"] <= 0:
        inv.pop("fishing_string", None)
    p["rod_broken"] = False
    result = await bd_save_data()
    if not result:
        if result.status in {"failed", "unavailable"}:
            p["rod_broken"] = True
            inv["fishing_string"] = int(inv.get("fishing_string", 0)) + 1
            return await interaction.response.send_message(
                "Repair could not be saved. Your string was returned; try again later.", ephemeral=True)
        return await interaction.response.send_message(
            "⚠️ Repair storage is uncertain. Do not retry or spend another string until an administrator checks /economy diagnose and the logs.",
            ephemeral=True)
    await interaction.response.send_message(
        "🔧 **Rod repaired!** One Fishing String was used. You're ready to cast again. 🎣",
        ephemeral=True)

try:
    bot.tree.add_command(_craft_group)
except discord.app_commands.CommandAlreadyRegistered:
    pass

