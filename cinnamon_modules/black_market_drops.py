"""Durable, time-limited public Black Market drops.

This module is executed in main.py's shared runtime after advanced_economy.py.
All stock, member caps, scheduler markers and audit events live in the existing
Upstash-backed advanced_features_data snapshot; no second economy is created.
"""
import asyncio as _bm_asyncio
import copy as _bm_copy
import random as _bm_random
import uuid as _bm_uuid


_BM_DROP_LOCKS = {}
_BM_REGISTERED_MESSAGES = set()
_BM_DROP_SECONDS = 20 * 60


def _bm_state_root(key):
    root = ADVANCED_FEATURES.get(key)
    if not isinstance(root, dict):
        root = {}
        ADVANCED_FEATURES[key] = root
    return root


def _bm_config_root():
    return _bm_state_root("black_market_drop_config_v1")


def _bm_drop_root():
    return _bm_state_root("black_market_drops_v1")


def _bm_scheduler_root():
    return _bm_state_root("black_market_drop_scheduler_v1")


def _bm_audit_root():
    return _bm_state_root("black_market_drop_audit_v1")


def _bm_cleanup_root():
    return _bm_state_root("black_market_drop_cleanup_v1")


def _bm_queue_cleanup(guild_id, drop):
    rows = _bm_cleanup_root().setdefault(str(int(guild_id)), [])
    if not isinstance(rows, list):
        rows = []
        _bm_cleanup_root()[str(int(guild_id))] = rows
    drop_id = str(drop.get("drop_id", ""))
    for index, row in enumerate(rows):
        if isinstance(row, dict) and str(row.get("drop_id", "")) == drop_id:
            rows[index] = _bm_copy.deepcopy(drop)
            return
    rows.append(_bm_copy.deepcopy(drop))
    del rows[:-100]


def _bm_remove_cleanup(guild_id, drop_id):
    root = _bm_cleanup_root()
    key = str(int(guild_id))
    rows = root.get(key, [])
    if not isinstance(rows, list):
        root.pop(key, None)
        return
    rows = [row for row in rows if not isinstance(row, dict) or str(row.get("drop_id", "")) != str(drop_id)]
    if rows:
        root[key] = rows
    else:
        root.pop(key, None)


def _bm_date():
    return cinnamon_now().date().isoformat()


def _bm_drop_is_expired(drop, now=None):
    if not isinstance(drop, dict) or drop.get("status") != "active":
        return True
    try:
        expiry = float(drop.get("expires_at", 0))
    except (TypeError, ValueError):
        return True
    current = time.time() if now is None else float(now)
    return expiry <= current


def _bm_daily_spawn_due(last_drop_date, today):
    return str(last_drop_date or "") != str(today)


def _bm_member_cap_reached(drop, user_id, item_id, limit, quantity=1):
    try:
        cap = int(limit or 0)
        requested = int(quantity)
        root = drop.get("purchase_counts", {})
        member = root.get(str(int(user_id)), {}) if isinstance(root, dict) else {}
        current = int(member.get(str(item_id), 0)) if isinstance(member, dict) else 0
    except (TypeError, ValueError, AttributeError):
        return True
    return requested < 1 or cap < 0 or (cap > 0 and current + requested > cap)


def _bm_manual_spawn_allowed(member):
    checker = globals().get("cinnamon_command_access_decision")
    try:
        decision = checker(member, "black_market_spawn") if callable(checker) else None
        if decision is not None:
            return bool(decision)
        return bool(getattr(getattr(member, "guild_permissions", None), "administrator", False)
                    or getattr(member, "id", None) == getattr(getattr(member, "guild", None), "owner_id", None))
    except Exception:
        log.exception("Black Market spawn permission check failed")
        return False


def _bm_item_is_enabled(item_id, item):
    if not isinstance(item, dict):
        return False
    if "black_market_enabled" in item:
        return bool(item.get("black_market_enabled"))
    return str(item_id) in set(BLACK_MARKET_POOL)


def _bm_resolve_channel(guild, channel_id):
    """Resolve the configured channel, falling back to a public general chat."""
    try:
        channel_id = int(channel_id or 0)
    except (TypeError, ValueError):
        channel_id = 0
    channel = guild.get_channel(channel_id) if channel_id else None
    if channel is not None:
        return channel
    system = getattr(guild, "system_channel", None)
    candidates = [system] if system is not None else []
    candidates.extend(
        channel for channel in getattr(guild, "text_channels", [])
        if str(getattr(channel, "name", "")).lower() in {"general", "general-chat", "chat"}
    )
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            permissions = candidate.permissions_for(guild.me)
            if permissions.send_messages and permissions.embed_links:
                return candidate
        except Exception:
            continue
    return None


def _bm_make_drop_items(guild_id, drop_id):
    pool = [
        (item_id, item) for item_id, item in ECONOMY_ITEMS.items()
        if _bm_item_is_enabled(item_id, item)
    ]
    if not pool:
        return {}
    rng = _bm_random.Random(f"cinnamon-black-market:{guild_id}:{drop_id}")
    rng.shuffle(pool)
    stock = {}
    for item_id, item in pool[:7]:
        try:
            base = max(100, int(item.get("price", 1000)))
        except (TypeError, ValueError):
            continue
        multiplier = rng.choice([0.65, 0.8, 0.9, 1.1, 1.25, 1.5])
        try:
            cap = max(0, int(item.get("per_member_limit", 0) or 0))
        except (TypeError, ValueError):
            cap = 0
        stock[str(item_id)] = {
            "quantity": rng.randint(1, 6),
            "price": max(100, int(base * multiplier)),
            "per_member_limit": cap,
        }
    return stock


async def _bm_emit_log(guild_id, title, description, actor_id=None, result="success", fields=None):
    writer = globals().get("send_log")
    if not callable(writer):
        return
    try:
        audit_fields = [
            ("Actor", f"Black Market staff ({int(actor_id)})" if actor_id else "Automatic scheduler"),
            ("Result", str(result)),
        ]
        audit_fields.extend(list(fields or [])[:12])
        await writer(
            int(guild_id),
            title=title,
            description=str(description)[:900],
            fields=audit_fields,
            category="shop_items",
        )
    except Exception:
        log.exception("Black Market drop audit delivery failed for guild %s", guild_id)


def _bm_append_audit(guild_id, action, actor_id, result, details, timestamp):
    rows = _bm_audit_root().setdefault(str(int(guild_id)), [])
    if not isinstance(rows, list):
        rows = []
        _bm_audit_root()[str(int(guild_id))] = rows
    event = {
        "guild_id": int(guild_id),
        "actor_id": int(actor_id) if actor_id else None,
        "action": str(action)[:80],
        "result": str(result)[:24],
        "details": str(details)[:1000],
        "timestamp": float(timestamp),
    }
    if not any(row.get("action") == event["action"] and row.get("details") == event["details"]
               and row.get("result") == event["result"] for row in rows if isinstance(row, dict)):
        rows.append(event)
    del rows[:-500]


async def _bm_delete_message(guild, drop):
    try:
        channel_id = int(drop.get("channel_id", 0) or 0)
        message_id = int(drop.get("message_id", 0) or 0)
    except (TypeError, ValueError):
        return True  # Malformed identifiers cannot refer to a fetchable Discord message.
    channel = guild.get_channel(channel_id) if channel_id else None
    if channel is None and channel_id:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.NotFound:
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False
    if channel is None or not message_id:
        return True
    try:
        message = await channel.fetch_message(message_id)
    except discord.NotFound:
        return True
    except discord.Forbidden:
        return False
    except discord.HTTPException as exc:
        if getattr(exc, "status", None) == 404:
            return True
        return False
    for attempt in range(3):
        try:
            await message.delete()
            return True
        except discord.NotFound:
            return True
        except discord.Forbidden:
            return False
        except discord.HTTPException as exc:
            if getattr(exc, "status", None) == 404:
                return True
            if getattr(exc, "status", None) != 429 or attempt == 2:
                log.warning("Black Market drop delete failed (guild=%s, status=%s)",
                            guild.id, getattr(exc, "status", None))
                return False
            retry_after = getattr(exc, "retry_after", None)
            if retry_after is None:
                retry_after = 2 ** attempt
            await _bm_asyncio.sleep(min(30.0, max(1.0, float(retry_after))))
    return False


async def _bm_expire_drop(guild, drop, *, now=None, reason="expired"):
    """Delete/disable the message, mark the record expired, and persist it."""
    if not isinstance(drop, dict):
        return False
    if drop.get("status") == "expired" and drop.get("message_deleted") and drop.get("expiry_saved"):
        return True
    current = time.time() if now is None else float(now)
    deleted = await _bm_delete_message(guild, drop) if not drop.get("message_deleted") else True
    drop["status"] = "expired"
    drop["expired_at"] = current
    drop["expiry_reason"] = str(reason)[:80]
    drop["message_deleted"] = bool(deleted)
    if deleted:
        _bm_remove_cleanup(guild.id, drop.get("drop_id", ""))
    else:
        _bm_queue_cleanup(guild.id, drop)
    audit_root = _bm_audit_root()
    audit_key = str(int(guild.id))
    audit_before = _bm_copy.deepcopy(audit_root.get(audit_key))
    audit_details = (
        f"drop_id={drop.get('drop_id')}; channel_id={drop.get('channel_id')}; "
        f"message_id={drop.get('message_id')}; deleted={deleted}"
    )
    _bm_append_audit(
        guild.id, "Black Market drop expired", None,
        "success" if deleted else "failure", audit_details, current,
    )
    try:
        saved = await bd_save_data()
    except Exception:
        saved = False
    if not saved:
        if audit_before is None:
            audit_root.pop(audit_key, None)
        else:
            audit_root[audit_key] = audit_before
        _bm_append_audit(
            guild.id, "Black Market drop expired", None, "failure",
            audit_details + "; durable_snapshot_save_failed=true", current,
        )
        try:
            saved = await bd_save_data()
        except Exception:
            saved = False
        log.error("Black Market expiry state save failed for guild %s", guild.id)
    drop["expiry_saved"] = bool(saved)
    await _bm_emit_log(
        guild.id, "🕶️ Black Market drop expired",
        f"drop_id={drop.get('drop_id')}; reason={reason}; message_deleted={deleted}; durable_save={bool(saved)}",
        result="success" if saved and deleted else "failure",
        fields=[("Drop ID", str(drop.get("drop_id", ""))),
                ("Channel ID", int(drop.get("channel_id", 0) or 0)),
                ("Message ID", int(drop.get("message_id", 0) or 0)),
                ("Expiry reason", str(reason)[:80]), ("Message deleted", bool(deleted))],
    )
    return bool(deleted and saved)


async def _bm_retry_cleanup_queue(guild, *, exclude_drop_id=None, now=None):
    rows = _bm_cleanup_root().get(str(guild.id), [])
    if not isinstance(rows, list):
        _bm_cleanup_root().pop(str(guild.id), None)
        return False
    for pending in list(rows):
        if not isinstance(pending, dict):
            continue
        if exclude_drop_id and str(pending.get("drop_id")) == str(exclude_drop_id):
            continue
        await _bm_expire_drop(guild, pending, now=now, reason="retry_cleanup_queue")
        return True
    return False


async def _bm_cleanup_guild_drop(guild, *, now=None):
    lock = _BM_DROP_LOCKS.setdefault(int(guild.id), _bm_asyncio.Lock())
    async with lock:
        record = _bm_drop_root().get(str(guild.id))
        if isinstance(record, dict):
            if record.get("status") == "active" and (
                    not record.get("drop_id") or not record.get("message_id")
                    or _bm_drop_is_expired(record, now)):
                await _bm_expire_drop(guild, record, now=now, reason="invalid_or_elapsed_drop")
                return True
            if record.get("status") == "active":
                try:
                    channel_id = int(record.get("channel_id", 0) or 0)
                except (TypeError, ValueError):
                    channel_id = 0
                if not channel_id:
                    await _bm_expire_drop(guild, record, now=now, reason="invalid_channel_id")
                    return True
                if guild.get_channel(channel_id) is None:
                    try:
                        await guild.fetch_channel(channel_id)
                    except discord.NotFound:
                        await _bm_expire_drop(guild, record, now=now, reason="channel_deleted")
                        return True
                    except (discord.Forbidden, discord.HTTPException):
                        pass
            if record.get("status") == "expired" and (
                    not record.get("message_deleted", False) or not record.get("expiry_saved", False)):
                await _bm_expire_drop(guild, record, now=now, reason="retry_cleanup")
                return True
            if record.get("status") == "active" and record.get("message_id"):
                try:
                    message_id = int(record["message_id"])
                except (TypeError, ValueError):
                    await _bm_expire_drop(guild, record, now=now, reason="invalid_message_id")
                    return True
                if message_id not in _BM_REGISTERED_MESSAGES:
                    try:
                        bot.add_view(BlackMarketDropView(guild.id, str(record["drop_id"])),
                                     message_id=message_id)
                        _BM_REGISTERED_MESSAGES.add(message_id)
                    except Exception:
                        log.exception("Could not restore Black Market drop view for guild %s", guild.id)
        return await _bm_retry_cleanup_queue(
            guild, exclude_drop_id=record.get("drop_id") if isinstance(record, dict) else None,
            now=now,
        )


async def _bm_purchase_drop_item(guild_id, drop_id, user_id, item_id, interaction_id=None):
    lock = _BM_DROP_LOCKS.setdefault(int(guild_id), _bm_asyncio.Lock())
    async with lock:
        record = _bm_drop_root().get(str(int(guild_id)))
        now = time.time()
        if (not isinstance(record, dict) or str(record.get("drop_id")) != str(drop_id)
                or record.get("status") != "active" or _bm_drop_is_expired(record, now)):
            return False, "This Black Market drop has expired."
        stock = record.get("items", {})
        listing = stock.get(str(item_id)) if isinstance(stock, dict) else None
        item = ECONOMY_ITEMS.get(str(item_id))
        if not isinstance(listing, dict) or not isinstance(item, dict):
            return False, "That Black Market listing is no longer available."
        try:
            price = int(listing.get("price", 0))
            quantity = int(listing.get("quantity", 0))
            cap = int(listing.get("per_member_limit", item.get("per_member_limit", 0)) or 0)
        except (TypeError, ValueError):
            return False, "That listing has invalid data and cannot be purchased."
        if price < 1 or quantity < 1:
            return False, "That Black Market listing has sold out."
        receipts = record.setdefault("processed_interactions", [])
        if not isinstance(receipts, list):
            return False, "Purchase retry records are malformed. Please contact an administrator."
        receipt = str(interaction_id or "")
        if receipt and receipt in receipts:
            return False, "That purchase request was already processed."
        if _bm_member_cap_reached(record, user_id, item_id, cap, 1):
            return False, f"You have reached this drop's limit of {cap} for that item."
        balance_key = (int(guild_id), int(user_id))
        old_balance = economy_balances.get(balance_key)
        inventory = economy_inventory_for(guild_id, user_id)
        if not isinstance(inventory, dict):
            return False, "Your inventory is unavailable right now. Please try again later."
        old_inventory = _bm_copy.deepcopy(inventory)
        old_listing = _bm_copy.deepcopy(listing)
        old_counts = _bm_copy.deepcopy(record.get("purchase_counts", {}))
        old_receipts = list(receipts)
        if economy_balance(guild_id, user_id) < price:
            return False, f"You need {price:,} Catnip to buy that item."
        economy_balances[balance_key] = economy_balance(guild_id, user_id) - price
        inventory[str(item_id)] = int(inventory.get(str(item_id), 0)) + 1
        listing["quantity"] = quantity - 1
        counts = record.setdefault("purchase_counts", {})
        member_counts = counts.setdefault(str(int(user_id)), {})
        member_counts[str(item_id)] = int(member_counts.get(str(item_id), 0)) + 1
        if receipt:
            receipts.append(receipt)
            del receipts[:-500]
        try:
            saved = await bd_save_data()
        except Exception:
            saved = False
        if not saved:
            if old_balance is None:
                economy_balances.pop(balance_key, None)
            else:
                economy_balances[balance_key] = old_balance
            inventory.clear()
            inventory.update(old_inventory)
            listing.clear()
            listing.update(old_listing)
            if old_counts:
                record["purchase_counts"] = old_counts
            else:
                record.pop("purchase_counts", None)
            record["processed_interactions"] = old_receipts
            return False, "Cinnamon couldn't save that purchase. Catnip, inventory and stock were restored."
        try:
            await economy_log(
                guild_id, title="🕶️ Black Market drop purchase",
                fields=[("Actor", f"Black Market member ({int(user_id)})"),
                        ("User ID", str(user_id)), ("Drop ID", str(drop_id)),
                        ("Item", str(item.get("name", item_id))),
                        ("Price", f"{price:,} Catnip"), ("Stock left", str(quantity - 1))],
            )
        except Exception:
            log.exception("Black Market purchase audit log failed for guild %s", guild_id)
        return True, f"Bought {item.get('emoji', '🐾')} {item.get('name', item_id)} for {price:,} Catnip."


class BlackMarketDropView(discord.ui.View):
    def __init__(self, guild_id, drop_id, items=None):
        super().__init__(timeout=None)
        self.guild_id = int(guild_id)
        self.drop_id = str(drop_id)
        record = _bm_drop_root().get(str(self.guild_id), {})
        listings = items if isinstance(items, dict) else record.get("items", {})
        for item_id, listing in list(listings.items())[:25]:
            item = ECONOMY_ITEMS.get(str(item_id), {})
            if not isinstance(item, dict) or not isinstance(listing, dict):
                continue
            try:
                price = int(listing.get("price", 0))
            except (TypeError, ValueError):
                continue
            label = f"{item.get('name', item_id)} · {price:,}"
            button = discord.ui.Button(
                label=label[:80], emoji=item.get("emoji", "🐾"),
                style=discord.ButtonStyle.primary,
                custom_id=f"cinnamon:bm:{self.drop_id}:{item_id}"[:100],
            )
            async def callback(interaction, selected_id=str(item_id)):
                record = _bm_drop_root().get(str(self.guild_id))
                if (not isinstance(record, dict) or record.get("drop_id") != self.drop_id
                        or record.get("status") != "active"
                        or _bm_drop_is_expired(record)):
                    return await cinnamon_send(interaction, "This Black Market drop has expired.", ephemeral=True)
                ok, message = await _bm_purchase_drop_item(
                    self.guild_id, self.drop_id, interaction.user.id, selected_id,
                    interaction_id=getattr(interaction, "id", None),
                )
                await cinnamon_send(interaction, message, ephemeral=True)
            button.callback = callback
            self.add_item(button)


async def _bm_record_spawn_failure(guild_id, actor_id, details, *, drop_id=None, channel_id=None, message_id=None, source="manual"):
    timestamp = time.time()
    _bm_append_audit(
        guild_id, "Black Market drop spawn", actor_id, "failure",
        f"drop_id={drop_id or 'not-created'}; channel_id={channel_id or 0}; message_id={message_id or 0}; source={source}; {details}",
        timestamp,
    )
    try:
        saved = await bd_save_data()
    except Exception:
        saved = False
    await _bm_emit_log(
        guild_id, "🕶️ Black Market spawn failed",
        f"drop_id={drop_id or 'not-created'}; source={source}; details={details}; audit_snapshot_saved={bool(saved)}",
        actor_id, "failure",
        fields=[("Drop ID", str(drop_id or "")), ("Channel ID", int(channel_id or 0)),
                ("Message ID", int(message_id or 0)), ("Spawn source", str(source)),
                ("Audit snapshot saved", bool(saved))],
    )


async def _bm_spawn_drop(guild, *, actor_id=None, source="manual"):
    gid = int(guild.id)
    lock = _BM_DROP_LOCKS.setdefault(gid, _bm_asyncio.Lock())
    async with lock:
        cfg = _bm_config_root().get(str(gid), {})
        try:
            channel_id = int(cfg.get("channel_id", 0) or 0) if isinstance(cfg, dict) else 0
        except (TypeError, ValueError):
            channel_id = 0
        channel = _bm_resolve_channel(guild, channel_id)
        if channel is None:
            await _bm_record_spawn_failure(
                gid, actor_id, "No configured or fallback general chat channel is available.", source=source
            )
            return False, "Configure a public general chat channel with Cinnamon's /setup or dashboard first."
        permissions = channel.permissions_for(guild.me)
        public_permissions = channel.permissions_for(guild.default_role)
        if not permissions.send_messages or not permissions.embed_links or not public_permissions.view_channel:
            await _bm_record_spawn_failure(
                gid, actor_id, "Cinnamon lacks Send Messages, Embed Links or public channel visibility.",
                channel_id=channel.id, source=source,
            )
            return False, "Cinnamon needs Send Messages and Embed Links in a public configured drop channel."
        existing = _bm_drop_root().get(str(gid))
        if isinstance(existing, dict) and existing.get("status") == "active":
            await _bm_expire_drop(guild, existing, reason="replaced_by_new_drop")
        old_record = _bm_copy.deepcopy(_bm_drop_root().get(str(gid)))
        scheduler = _bm_scheduler_root()
        old_scheduler = _bm_copy.deepcopy(scheduler.get(str(gid), {}))
        drop_id = _bm_uuid.uuid4().hex
        now = time.time()
        items = _bm_make_drop_items(gid, drop_id)
        if not items:
            await _bm_record_spawn_failure(
                gid, actor_id, "No Black Market items are enabled in the shared catalogue.",
                source=source,
            )
            return False, "No Black Market items are enabled in the shared catalogue."
        record = {
            "drop_id": drop_id, "guild_id": gid, "channel_id": int(channel.id),
            "message_id": None, "spawned_at": now, "expires_at": now + _BM_DROP_SECONDS,
            "status": "active", "spawn_type": str(source),
            "spawned_by": int(actor_id) if actor_id else None,
            "items": items, "purchase_counts": {},
        }
        embed = discord.Embed(
            title="🕶️ Cinnamon's Black Market Drop",
            description="Limited stock is available for **20 minutes**. Each item's per-member cap lasts for this drop only.\\n"
                        f"Closes <t:{int(record['expires_at'])}:R>.",
            color=discord.Color(0xD97732),
        )
        lines = []
        for item_id, listing in items.items():
            item = ECONOMY_ITEMS[item_id]
            cap = listing.get("per_member_limit", 0)
            cap_text = f" · limit {cap}/member" if cap else ""
            lines.append(f"{item.get('emoji', '🐾')} **{item.get('name', item_id)}** — {listing['price']:,} Catnip · stock {listing['quantity']}{cap_text}")
        embed.add_field(name="Today's listings", value="\\n".join(lines)[:1024], inline=False)
        embed.set_footer(text="Cinnamon • Black Market • 20-minute drop")
        view = BlackMarketDropView(gid, drop_id, items)
        try:
            message = await channel.send(embed=embed, view=view)
        except Exception as exc:
            await _bm_record_spawn_failure(
                gid, actor_id, f"Discord send failed: {type(exc).__name__}",
                drop_id=drop_id, channel_id=channel.id, source=source,
            )
            return False, "Cinnamon couldn't post the Black Market drop in that channel."
        record["message_id"] = int(message.id)
        _bm_drop_root()[str(gid)] = record
        if source == "daily":
            scheduler[str(gid)] = {"last_drop_date": _bm_date()}
        audit_root = _bm_audit_root()
        audit_key = str(gid)
        audit_before = _bm_copy.deepcopy(audit_root.get(audit_key))
        _bm_append_audit(
            gid, "Black Market drop spawned", actor_id, "success",
            f"drop_id={drop_id}; channel_id={channel.id}; message_id={message.id}; source={source}; expires_at={record['expires_at']}",
            now,
        )
        try:
            saved = await bd_save_data()
        except Exception:
            saved = False
        if not saved:
            if old_record is None:
                _bm_drop_root().pop(str(gid), None)
            else:
                _bm_drop_root()[str(gid)] = old_record
            if old_scheduler:
                scheduler[str(gid)] = old_scheduler
            else:
                scheduler.pop(str(gid), None)
            if audit_before is None:
                audit_root.pop(audit_key, None)
            else:
                audit_root[audit_key] = audit_before
            cleanup_ok = await _bm_delete_message(guild, record)
            await _bm_record_spawn_failure(
                gid, actor_id,
                f"Durable snapshot save failed; posted message cleanup succeeded={bool(cleanup_ok)}.",
                drop_id=drop_id, channel_id=channel.id, message_id=message.id, source=source,
            )
            return False, "The drop was not published because its Upstash snapshot could not be confirmed."
        bot.add_view(view, message_id=message.id)
        _BM_REGISTERED_MESSAGES.add(int(message.id))
        await _bm_emit_log(
            gid, "🕶️ Black Market drop spawned",
            f"drop_id={drop_id}; channel_id={channel.id}; message_id={message.id}; source={source}; expires_at={record['expires_at']}",
            actor_id, "success",
            fields=[("Drop ID", drop_id), ("Channel ID", int(channel.id)),
                    ("Message ID", int(message.id)), ("Spawn source", str(source)),
                    ("Expires At", float(record["expires_at"]))],
        )
        return True, f"Black Market drop posted in {channel.mention} for 20 minutes."


async def _bm_open_current_drop(interaction):
    gid = int(interaction.guild.id)
    record = _bm_drop_root().get(str(gid))
    if not isinstance(record, dict):
        return await cinnamon_send(interaction, "There is no active Black Market drop right now.", ephemeral=True)
    if record.get("status") != "active":
        message = "This Black Market drop has expired." if record.get("status") == "expired" else "There is no active Black Market drop right now."
        return await cinnamon_send(interaction, message, ephemeral=True)
    if _bm_drop_is_expired(record):
        await _bm_cleanup_guild_drop(interaction.guild)
        return await cinnamon_send(interaction, "This Black Market drop has expired.", ephemeral=True)
    try:
        channel_id = int(record.get("channel_id", 0) or 0)
    except (TypeError, ValueError):
        channel_id = 0
    channel = interaction.guild.get_channel(channel_id) if channel_id else None
    if channel is None:
        await _bm_cleanup_guild_drop(interaction.guild)
        return await cinnamon_send(interaction, "This Black Market drop has expired because its channel is unavailable.", ephemeral=True)
    return await cinnamon_send(
        interaction,
        f"A Black Market drop is active in {channel.mention} until <t:{int(record['expires_at'])}:R>.",
        ephemeral=True,
    )


async def _bm_prefix_open_current_drop(ctx):
    record = _bm_drop_root().get(str(ctx.guild.id))
    if not isinstance(record, dict):
        return await ctx.reply("There is no active Black Market drop right now.", mention_author=False)
    if record.get("status") != "active" or _bm_drop_is_expired(record):
        await _bm_cleanup_guild_drop(ctx.guild)
        return await ctx.reply("This Black Market drop has expired.", mention_author=False)
    try:
        channel_id = int(record.get("channel_id", 0) or 0)
    except (TypeError, ValueError):
        channel_id = 0
    channel = ctx.guild.get_channel(channel_id) if channel_id else None
    if channel is None:
        await _bm_cleanup_guild_drop(ctx.guild)
        return await ctx.reply("This Black Market drop has expired because its channel is unavailable.", mention_author=False)
    return await ctx.reply(
        f"A Black Market drop is active in {channel.mention} until <t:{int(record['expires_at'])}:R>.",
        mention_author=False,
    )


@bot.tree.command(name="black-market-spawn", description="Staff: spawn a 20-minute Black Market drop")
@app_commands.guild_only()
async def black_market_spawn_cmd(interaction: discord.Interaction):
    if not _bm_manual_spawn_allowed(interaction.user):
        return await cinnamon_send(interaction, "You don't have the Cinnamon Black Market Spawn permission.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    ok, message = await _bm_spawn_drop(interaction.guild, actor_id=interaction.user.id, source="manual")
    await interaction.followup.send(message, ephemeral=True)


@tasks.loop(seconds=30)
async def _bm_drop_scheduler():
    today = _bm_date()
    for guild in list(bot.guilds):
        try:
            await _bm_cleanup_guild_drop(guild)
            cfg = _bm_config_root().get(str(guild.id), {})
            try:
                channel_id = int(cfg.get("channel_id", 0) or 0) if isinstance(cfg, dict) else 0
            except (TypeError, ValueError):
                channel_id = 0
            if not channel_id:
                continue
            active = _bm_drop_root().get(str(guild.id))
            if isinstance(active, dict) and active.get("status") == "active" and not _bm_drop_is_expired(active):
                continue
            scheduler_cfg = _bm_scheduler_root().get(str(guild.id), {})
            if not isinstance(scheduler_cfg, dict):
                scheduler_cfg = {}
            last = scheduler_cfg.get("last_drop_date")
            if _bm_daily_spawn_due(last, today):
                await _bm_spawn_drop(guild, actor_id=None, source="daily")
        except Exception:
            log.exception("Black Market scheduler failed for guild %s", guild.id)


@bot.listen("on_ready")
async def _bm_drop_on_ready():
    for guild in list(bot.guilds):
        try:
            await _bm_cleanup_guild_drop(guild)
        except Exception:
            log.exception("Black Market startup cleanup failed for guild %s", guild.id)
    if not _bm_drop_scheduler.is_running():
        _bm_drop_scheduler.start()
