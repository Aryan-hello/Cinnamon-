"""Cinnamon feature module.


Loaded by main.py into Cinnamon's shared runtime namespace. This is still
one Discord bot and one process; this file is not a separate bot.
Do not run this file directly.
"""

@bot.tree.command(name="cinnamon-pet", description="Give Cinnamon the server mascot some pets")
async def pet(interaction: discord.Interaction):
    mood = await _cm_action(interaction.guild, interaction.user, "pet") if interaction.guild else ""
    await cinnamon_send(interaction, "*melts into a puddle of fluff, purring loudly* Purrrrr... more, please?\n" + mood)


@bot.tree.command(name="treat", description="Offer Cinnamon a treat")
async def treat(interaction: discord.Interaction):
    mood = await _cm_action(interaction.guild, interaction.user, "talk") if interaction.guild else ""
    await cinnamon_send(interaction, "*ears perk up, pupils go huge* Tuna?? Churu?? ANYTHING?? *sits so politely*\n" + mood)


@bot.tree.command(name="nap", description="Let Cinnamon take a nap")
async def nap(interaction: discord.Interaction):
    await cinnamon_send(interaction, 
        "*curls into a tight loaf on the nearest keyboard* Zzz... five more minutes..."
    )


@bot.tree.command(name="zoomies", description="Uh oh, Cinnamon has the zoomies")
async def zoomies(interaction: discord.Interaction):
    await cinnamon_send(interaction, 
        "*tears across the room sideways, tail puffed* WHO TURNED ON THE FLOOR IS LAVA?!"
    )


# ---------------------------------------------------------------------------
# AI channel configuration (mods only)
# ---------------------------------------------------------------------------

@bot.tree.command(name="aichannel", description="Set Cinnamon's conversation channel; mention, reply, or call her name to chat")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def aichannel(interaction: discord.Interaction):
    ai_channels[interaction.guild.id] = interaction.channel.id
    await bd_save_data()
    await cinnamon_send(interaction, 
        f"*claims {interaction.channel.mention} as her own* My conversation corner! Mention me, reply to me, or call my name when you want to chat."
    )
    await send_log(
        interaction.guild.id, title="⚙️ AI channel set", interaction=interaction,
        fields=[("Channel", interaction.channel.mention)],
    )


@bot.tree.command(name="disableaichannel", description="Remove Cinnamon's designated conversation channel")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def disableaichannel(interaction: discord.Interaction):
    removed = ai_channels.pop(interaction.guild.id, None)
    await bd_save_data()
    if removed:
        await cinnamon_send(interaction, 
            "*stretches and wanders off* Conversation corner cleared. You can still mention me, reply to me, or call my name in enabled channels."
        )
        await send_log(interaction.guild.id, title="⚙️ AI channel disabled", interaction=interaction)
    else:
        await cinnamon_send(interaction, 
            "*blinks* There wasn't an AI channel set for this server.", ephemeral=True
        )


@bot.tree.command(name="disableai", description="Stop Cinnamon from talking in this channel at all")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def disableai(interaction: discord.Interaction):
    disabled_channels[interaction.guild.id].add(interaction.channel.id)
    await bd_save_data()
    await cinnamon_send(interaction, 
        "*curls up and goes quiet* Won't respond in this channel anymore, even if mentioned."
    )
    await send_log(
        interaction.guild.id, title="⚙️ Channel muted for AI", interaction=interaction,
        fields=[("Channel", interaction.channel.mention)],
    )


@bot.tree.command(name="enableai", description="Let Cinnamon talk in this channel again")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def enableai(interaction: discord.Interaction):
    disabled_channels[interaction.guild.id].discard(interaction.channel.id)
    await bd_save_data()
    await cinnamon_send(interaction, "*perks back up* I can talk here again!")
    await send_log(
        interaction.guild.id, title="⚙️ Channel re-enabled for AI", interaction=interaction,
        fields=[("Channel", interaction.channel.mention)],
    )


@bot.tree.command(name="logchannel", description="Set this channel as Cinnamon's log channel for mod actions and errors")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def logchannel(interaction: discord.Interaction):
    log_channels[interaction.guild.id] = interaction.channel.id
    await secure_log_channel(interaction.channel)
    await bd_save_data()
    status = await storage_status()
    icon = "✅" if status["connected"] else "⚠️"
    await cinnamon_send(interaction, 
        f"*sets up a little logbook in {interaction.channel.mention}* "
        f"I'll post mod actions, config changes, and errors here from now on.\n\n"
        f"{icon} **Storage:** {status['backend']} — {status['detail']}"
    )
    await send_log(
        interaction.guild.id,
        title="📋 Log channel set",
        description=f"This channel is now Cinnamon's log channel.",
        color=discord.Color.blurple(),
        interaction=interaction,
        fields=[("Storage backend", status["backend"]), ("Connected", "Yes" if status["connected"] else "No")],
    )


@bot.tree.command(name="disablelogchannel", description="Stop Cinnamon from posting logs anywhere in this server")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
async def disablelogchannel(interaction: discord.Interaction):
    removed = log_channels.pop(interaction.guild.id, None)
    await bd_save_data()
    if removed:
        await cinnamon_send(interaction, "*closes the logbook* Stopped logging actions for this server.")
        await send_log(interaction.guild.id, title="📋 Main log channel disabled", interaction=interaction, category="setup",
                       fields=[("Previous channel ID", str(removed))])
    else:
        await cinnamon_send(interaction, 
            "*blinks* There wasn't a log channel set for this server.", ephemeral=True
        )


# ---------------------------------------------------------------------------
# Moderation commands (mods only)
# ---------------------------------------------------------------------------

@bot.tree.command(name="kick", description="Kick a member from the server")
@app_commands.describe(member="Who to kick", reason="Why are they being kicked?")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(kick_members=True)
async def kick(interaction: discord.Interaction, member: discord.Member,
               reason: app_commands.Range[str, 1, 300] = "No reason given"):
    await member.kick(reason=reason)
    case_id = next_case(interaction.guild.id)
    await bd_save_data()
    await cinnamon_send(interaction, f"*escorts {member.mention} out with a paw* Kicked. Reason: {reason}")
    await send_log(
        interaction.guild.id, title="👢 Member kicked", color=discord.Color.orange(), interaction=interaction,
        fields=[("Case", f"#{case_id}"), ("Member", f"{member} ({member.id})"), ("Reason", reason)],
    )


@bot.tree.command(name="ban", description="Ban a member from the server")
@app_commands.describe(member="Who to ban", reason="Why are they being banned?")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member,
              reason: app_commands.Range[str, 1, 300] = "No reason given"):
    await member.ban(reason=reason, delete_message_seconds=0)
    case_id = next_case(interaction.guild.id)
    await bd_save_data()
    await cinnamon_send(interaction, f"*hisses and swats {member.mention} out the door* Banned. Reason: {reason}")
    await send_log(
        interaction.guild.id, title="🔨 Member banned", color=discord.Color.red(), interaction=interaction,
        fields=[("Case", f"#{case_id}"), ("Member", f"{member} ({member.id})"), ("Reason", reason)],
    )


@bot.tree.command(name="unban", description="Unban a user using their user ID")
@app_commands.describe(user_id="The numeric ID of the user to unban")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user_id: str):
    try:
        await interaction.guild.unban(discord.Object(id=int(user_id)))
        temp_bans.pop((interaction.guild.id, int(user_id)), None)  # in case it was also a tempban
        case_id = next_case(interaction.guild.id)
        await bd_save_data()
        await cinnamon_send(interaction, f"*nudges the door back open* Unbanned <@{user_id}>.")
        await send_log(
            interaction.guild.id, title="🔓 Member unbanned", color=discord.Color.green(), interaction=interaction,
            fields=[("Case", f"#{case_id}"), ("User ID", str(int(user_id)))],
        )
    except (ValueError, discord.NotFound):
        await cinnamon_send(interaction, 
            "*tilts head* Couldn't find that user ID on the ban list.", ephemeral=True
        )


@bot.tree.command(name="mute", description="Timeout a member so they can't send messages for a while")
@app_commands.describe(member="Who to mute", minutes="How many minutes to mute for", reason="Why are they being muted?")
@app_commands.guild_only()
@app_commands.checks.has_permissions(moderate_members=True)
@app_commands.checks.bot_has_permissions(moderate_members=True)
async def mute(interaction: discord.Interaction, member: discord.Member, minutes: int = 10,
               reason: app_commands.Range[str, 1, 300] = "No reason given"):
    await member.timeout(datetime.timedelta(minutes=minutes), reason=reason)
    case_id = next_case(interaction.guild.id)
    await bd_save_data()
    await cinnamon_send(interaction, 
        f"*sits on {member.mention}'s keyboard* Muted for {minutes} minute(s). Reason: {reason}"
    )
    await send_log(
        interaction.guild.id, title="🔇 Member muted", color=discord.Color.orange(), interaction=interaction,
        fields=[("Case", f"#{case_id}"), ("Member", f"{member} ({member.id})"), ("Duration", f"{minutes} min"), ("Reason", reason)],
    )


@bot.tree.command(name="unmute", description="Remove a member's timeout early")
@app_commands.describe(member="Who to unmute")
@app_commands.guild_only()
@app_commands.checks.has_permissions(moderate_members=True)
@app_commands.checks.bot_has_permissions(moderate_members=True)
async def unmute(interaction: discord.Interaction, member: discord.Member):
    await member.timeout(None)
    case_id = next_case(interaction.guild.id)
    await bd_save_data()
    await cinnamon_send(interaction, f"*hops off the keyboard* {member.mention} can talk again.")
    await send_log(
        interaction.guild.id, title="🔊 Member unmuted", color=discord.Color.green(), interaction=interaction,
        fields=[("Case", f"#{case_id}"), ("Member", f"{member} ({member.id})")],
    )


@bot.tree.command(name="purge", description="Delete a number of recent messages in this channel")
@app_commands.describe(amount="How many messages to delete (1-100)")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(manage_messages=True)
async def purge(interaction: discord.Interaction, amount: int):
    await interaction.response.defer(ephemeral=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"*sweeps up {len(deleted)} messages with her tail* All tidy now!", ephemeral=True)
    await send_log(
        interaction.guild.id, title="🧹 Messages purged", color=discord.Color.light_grey(), interaction=interaction,
        fields=[("Channel", interaction.channel.mention), ("Deleted", str(len(deleted)))],
    )


@bot.tree.command(name="slowmode", description="Set slowmode (message rate limit) for a channel")
@app_commands.describe(
    seconds="Seconds each member must wait between messages (0 turns it off, max 21600 = 6 hours)",
    channel="Channel to apply it to (defaults to this channel)",
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(manage_channels=True)
async def slowmode(interaction: discord.Interaction, seconds: int,
                    channel: discord.TextChannel = None):
    target = channel or interaction.channel
    await target.edit(slowmode_delay=seconds)
    if seconds == 0:
        msg = f"*stops pacing the room* Slowmode's off in {target.mention}."
    else:
        msg = f"*sets a little hourglass* Slowmode set to {seconds}s in {target.mention}."
    await cinnamon_send(interaction, msg)
    await send_log(
        interaction.guild.id, title="🐌 Slowmode changed", color=discord.Color.blurple(), interaction=interaction,
        fields=[("Channel", target.mention), ("Seconds", str(seconds))],
    )


# ---------------------------------------------------------------------------
# Role commands (mods only) — grouped under /role
# ---------------------------------------------------------------------------

role_group = app_commands.Group(name="role", description="Add roles to members")


@role_group.command(name="add", description="Add a role to one specific member")
@app_commands.describe(member="Who to give the role to", role="Which role to add")
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(manage_roles=True)
async def role_add(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    await member.add_roles(role, reason=f"/role add run by {interaction.user}")
    await cinnamon_send(interaction, 
        f"*drapes **{role.name}** over {member.mention}* Done!",
        allowed_mentions=discord.AllowedMentions(roles=False),
    )
    await send_log(
        interaction.guild.id, title="🏷️ Role added", color=discord.Color.green(), interaction=interaction,
        fields=[("Member", f"{member} ({member.id})"), ("Role", role.name)],
    )


@role_group.command(name="add-all", description="Add a role to every member in the server")
@app_commands.describe(
    role="Which role to add to everyone",
    include_bots="Also give the role to bot accounts (default: no)",
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(administrator=True)
@app_commands.checks.bot_has_permissions(manage_roles=True)
async def role_add_all(interaction: discord.Interaction, role: discord.Role, include_bots: bool = False):
    if role.is_default():
        await cinnamon_send(interaction, "*tilts head* Everyone already has @everyone!", ephemeral=True)
        return
    if role >= interaction.guild.me.top_role:
        await cinnamon_send(interaction, 
            "*can't quite reach that high* That role sits above (or level with) my own top role — "
            "move my role above it in Server Settings → Roles first.", ephemeral=True
        )
        return

    await interaction.response.defer(thinking=True)
    targets = [m for m in interaction.guild.members if role not in m.roles and (include_bots or not m.bot)]

    added, failed = 0, 0
    for member in targets:
        try:
            await member.add_roles(role, reason=f"/role add-all run by {interaction.user}")
            added += 1
        except discord.HTTPException:
            failed += 1

    summary = f"*stamps **{role.name}** onto {added} member(s)* All done!"
    if failed:
        summary += f" ({failed} couldn't be given the role — probably role hierarchy.)"
    await interaction.followup.send(summary, allowed_mentions=discord.AllowedMentions(roles=False))
    await send_log(
        interaction.guild.id, title="🏷️ Role added to all members", color=discord.Color.green(), interaction=interaction,
        fields=[("Role", role.name), ("Added", str(added)), ("Failed", str(failed))],
    )


bot.tree.add_command(role_group)


# ---------------------------------------------------------------------------
# Friendly errors for missing permissions, instead of a raw Discord error
# ---------------------------------------------------------------------------

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    # Command exceptions arrive wrapped in CommandInvokeError — unwrap to get
    # at the real Discord exception so we can tell what actually went wrong.
    original = error.original if isinstance(error, app_commands.CommandInvokeError) else error

    if isinstance(error, app_commands.MissingPermissions):
        msg = "*narrows eyes* You don't have the paws for that command."
    elif isinstance(error, app_commands.BotMissingPermissions):
        msg = "*paws helplessly* I don't have permission to do that — check my role's permissions in Server Settings."
    elif isinstance(original, discord.Forbidden):
        # The classic cause: Discord blocks the action even with the right permission
        # if the bot's role isn't positioned above the target's highest role (or if
        # the target has Administrator, for timeouts specifically).
        msg = (
            "*paws helplessly* Discord won't let me do that to them. This usually means "
            "my role needs to be moved *above* their role in Server Settings → Roles "
            "(drag my role near the top). Members with Administrator also can't be muted, "
            "by Discord's own rules."
        )
    elif isinstance(original, discord.NotFound):
        msg = "*tilts head* Couldn't find that — they may have already left, or it no longer exists."
    else:
        log.error(f"Command error in /{interaction.command.name if interaction.command else '?'}: {original!r}")
        msg = "*knocks something off a shelf* Something went wrong running that."

    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await cinnamon_send(interaction, msg, ephemeral=True)

    await send_log(
        interaction.guild.id if interaction.guild else None,
        title="⚠️ Command error",
        description=(
            f"`/{interaction.command.name if interaction.command else 'unknown'}` "
            f"failed with: `{original!r}`"
        ),
        color=discord.Color.red(),
        interaction=interaction,
        category=_command_log_category(interaction.command.qualified_name if interaction.command else ""),
    )

    await _send_admin_error_dm(
        interaction.user,
        command_name="/" + (interaction.command.qualified_name if interaction.command else "unknown"),
        error=error,
        context=f"Server: {interaction.guild.name if interaction.guild else 'DM'} | Channel: {getattr(interaction.channel, 'name', 'unknown')}",
    )

# ---------------------------------------------------------------------------
# Keep-alive web server (Koyeb / Render free tiers expect something bound
# to $PORT). Runs in a background thread alongside the bot.
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Temporary roles: persisted expiries with hierarchy checks and safe rollback.
# ---------------------------------------------------------------------------
_TEMP_ROLE_KEY = "cinnamon_temporary_roles_v1"
_TEMP_ROLE_LOOP_STARTED = False

def _temp_role_root(guild_id):
    root = advanced_features_data.setdefault(_TEMP_ROLE_KEY, {})
    return root.setdefault(str(int(guild_id)), {})

_TEMP_ROLE_LOCKS = {}

async def _temp_role_save():
    """Treat raised storage errors like failed saves so Discord role changes roll back."""
    try:
        return bool(await bd_save_data())
    except Exception:
        log.exception("Temporary-role persistence failed")
        return False

def _temp_role_serialized(func):
    import functools
    @functools.wraps(func)
    async def wrapper(interaction, *args, **kwargs):
        lock = _TEMP_ROLE_LOCKS.setdefault(int(interaction.guild.id), asyncio.Lock())
        async with lock:
            return await func(interaction, *args, **kwargs)
    return wrapper

def _temp_role_actor_can_manage(interaction, role):
    guild = interaction.guild
    actor = interaction.user
    me = guild.me
    access = globals().get("cinnamon_command_access_decision")
    role_decision = access(actor, "role_changes") if callable(access) else None
    if role_decision is False:
        return False, "You don't have a Cinnamon Role Changes role."
    role_allowed = role_decision is True
    if not role_allowed and not actor.guild_permissions.manage_roles:
        return False, "Manage Roles permission or an allowed Cinnamon Role Changes role is required."
    if role.is_default() or role.managed:
        return False, "The @everyone and integration-managed roles cannot be assigned temporarily."
    if not role_allowed and actor.id != guild.owner_id and role >= actor.top_role:
        return False, "Your highest role must be above the role you want to manage."
    if not me.guild_permissions.manage_roles:
        return False, "Cinnamon needs Manage Roles permission."
    if role >= me.top_role:
        return False, "Move Cinnamon's bot role above the role you want to manage."
    return True, ""

temprole_group = app_commands.Group(name="temprole", description="Grant roles that Cinnamon automatically removes after a duration")

@temprole_group.command(name="grant", description="Give a member a role temporarily")
@app_commands.guild_only()
@_temp_role_serialized
@app_commands.describe(member="Member receiving the role", role="Role to grant",
                       duration_minutes="How long the role lasts (1 minute to 1 year)",
                       reason="Optional moderation note")
async def temporary_role_grant(interaction: discord.Interaction, member: discord.Member,
        role: discord.Role, duration_minutes: app_commands.Range[int, 1, 525600],
        reason: str = ""):
    allowed, error = _temp_role_actor_can_manage(interaction, role)
    if not allowed:
        return await cinnamon_send(interaction, error, ephemeral=True)
    if member.bot and member.id == bot.user.id:
        return await cinnamon_send(interaction, "I can't assign a temporary role to myself.", ephemeral=True)
    now = int(time.time())
    key = f"{member.id}:{role.id}"
    records = _temp_role_root(interaction.guild.id)
    previous = records.get(key)
    had_role = role in member.roles
    expiry = now + int(duration_minutes) * 60
    try:
        if not had_role:
            await member.add_roles(role, reason=f"Temporary role by {interaction.user}: {reason[:300]}")
        records[key] = {"member_id": int(member.id), "role_id": int(role.id),
                        "expires_at": expiry, "assigned_by": int(interaction.user.id),
                        "reason": str(reason).strip()[:300], "created_at": now}
        if not await _temp_role_save():
            if previous is None:
                records.pop(key, None)
            else:
                records[key] = previous
            if not had_role:
                try:
                    await member.remove_roles(role, reason="Temporary role save failed; rolling back")
                except discord.HTTPException:
                    log.exception("Temporary role rollback failed for %s", key)
            return await cinnamon_send(interaction, "Couldn't safely save the temporary role. The change was rolled back where possible.", ephemeral=True)
    except discord.Forbidden:
        return await cinnamon_send(interaction, "Discord blocked that role change. Check role hierarchy and permissions.", ephemeral=True)
    except discord.HTTPException:
        return await cinnamon_send(interaction, "Discord couldn't apply the role. No temporary assignment was recorded.", ephemeral=True)
    await cinnamon_send(interaction, f"Granted {role.mention} to {member.mention} until <t:{expiry}:F>.", ephemeral=True)
    await send_log(interaction.guild.id, title="⏳ Temporary role granted", interaction=interaction,
                   category="moderation", fields=[("Member", f"{member} ({member.id})"),
                   ("Role", f"{role.name} ({role.id})"), ("Expires", f"<t:{expiry}:F>"),
                   ("Reason", str(reason).strip()[:300] or "Not provided")])

@temprole_group.command(name="revoke", description="Remove a tracked temporary role early")
@app_commands.guild_only()
@_temp_role_serialized
@app_commands.describe(member="Member losing the role", role="Temporary role to remove")
async def temporary_role_revoke(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    allowed, error = _temp_role_actor_can_manage(interaction, role)
    if not allowed:
        return await cinnamon_send(interaction, error, ephemeral=True)
    records = _temp_role_root(interaction.guild.id)
    key = f"{member.id}:{role.id}"
    previous = records.get(key)
    if not previous:
        return await cinnamon_send(interaction, "That member doesn't have a tracked temporary assignment for this role.", ephemeral=True)
    try:
        if role in member.roles:
            await member.remove_roles(role, reason=f"Temporary role revoked by {interaction.user}")
        records.pop(key, None)
        if not await _temp_role_save():
            records[key] = previous
            if role not in member.roles:
                try:
                    await member.add_roles(role, reason="Temporary role revoke save failed; restoring")
                except discord.HTTPException:
                    log.exception("Temporary role revoke rollback failed for %s", key)
            return await cinnamon_send(interaction, "Couldn't safely save the revocation; the assignment was restored where possible.", ephemeral=True)
    except discord.Forbidden:
        return await cinnamon_send(interaction, "Discord blocked that role removal. Check role hierarchy and permissions.", ephemeral=True)
    except discord.HTTPException:
        return await cinnamon_send(interaction, "Discord couldn't remove the role.", ephemeral=True)
    await cinnamon_send(interaction, f"Removed temporary {role.mention} from {member.mention}.", ephemeral=True)
    await send_log(interaction.guild.id, title="⏳ Temporary role revoked", interaction=interaction,
                   category="moderation", fields=[("Member", f"{member} ({member.id})"),
                   ("Role", f"{role.name} ({role.id})")])

@temprole_group.command(name="list", description="List tracked temporary roles for a member")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_roles=True)
async def temporary_role_list(interaction: discord.Interaction, member: discord.Member | None = None):
    records = _temp_role_root(interaction.guild.id)
    selected = [(key, value) for key, value in records.items()
                if isinstance(value, dict) and (member is None or int(value.get("member_id", 0)) == member.id)]
    selected.sort(key=lambda pair: int(pair[1].get("expires_at", 0)))
    lines = []
    for key, value in selected[:20]:
        target = interaction.guild.get_member(int(value.get("member_id", 0)))
        role = interaction.guild.get_role(int(value.get("role_id", 0)))
        lines.append(f"{target.mention if target else 'Member ' + str(value.get('member_id'))} · {role.mention if role else 'Deleted role'} · <t:{int(value.get('expires_at', 0))}:R>")
    await cinnamon_send(interaction, "\\n".join(lines) or "No tracked temporary roles.", ephemeral=True)

@tasks.loop(minutes=1)
async def _temporary_role_expiry_loop():
    now = int(time.time())
    for guild_key, records in list(advanced_features_data.get(_TEMP_ROLE_KEY, {}).items()):
        if not str(guild_key).isdigit() or not isinstance(records, dict):
            continue
        guild = bot.get_guild(int(guild_key))
        if guild is None:
            continue
        for key, record in list(records.items()):
            lock = _TEMP_ROLE_LOCKS.setdefault(guild.id, asyncio.Lock())
            async with lock:
                if not isinstance(record, dict) or int(record.get("expires_at", 0)) > now:
                    continue
                member_id, role_id = int(record.get("member_id", 0)), int(record.get("role_id", 0))
                member = guild.get_member(member_id)
                if member is None:
                    try:
                        member = await guild.fetch_member(member_id)
                    except discord.NotFound:
                        # The member left the server; the stale assignment can be archived.
                        member = None
                    except discord.Forbidden:
                        # Do not discard the expiry record if Discord temporarily
                        # prevents Cinnamon from checking/removing the member role.
                        log.warning("Cannot inspect member %s while expiring temporary role %s", member_id, key)
                        continue
                    except discord.HTTPException:
                        continue
                role = guild.get_role(role_id)
                if member and role and role in member.roles:
                    try:
                        await member.remove_roles(role, reason="Cinnamon temporary role expired")
                    except discord.HTTPException:
                        log.exception("Could not expire temporary role %s", key)
                        continue
                previous = record
                records.pop(key, None)
                if not await _temp_role_save():
                    records[key] = previous
                    log.error("Could not persist expiry for temporary role %s", key)
                    if member and role and role not in member.roles:
                        try:
                            await member.add_roles(role, reason="Temporary role expiry save failed; restoring")
                        except discord.HTTPException:
                            log.exception("Temporary role expiry rollback failed for %s", key)
                    continue
                if member and role:
                    await send_log(guild.id, title="⌛ Temporary role expired",
                        description=f"Removed {role.mention} from {member.mention}.",
                        category="moderation", fields=[("Role ID", str(role_id)), ("Member ID", str(member_id))])

@bot.listen("on_ready")
async def _temporary_role_start():
    global _TEMP_ROLE_LOOP_STARTED
    if not _TEMP_ROLE_LOOP_STARTED:
        _TEMP_ROLE_LOOP_STARTED = True
        if not _temporary_role_expiry_loop.is_running():
            _temporary_role_expiry_loop.start()

bot.tree.add_command(temprole_group)
