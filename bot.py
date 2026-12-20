import os
import re
import time
import asyncio
import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv
from datetime import datetime, timezone

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1582389088592330782
SUPPORT_CHANNEL_ID = int(os.getenv("SUPPORT_CHANNEL_ID", "0"))  # the FORUM channel ID
STAFF_ROLE_ID = int(os.getenv("STAFF_ROLE_ID", "0"))

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

# RSS Helper branding
PURPLE = 0x8B5CF6
GOLD = 0xF2C879
GREEN = 0x57F287
RED = 0xED4245

FOOTER = "RSS Helper  •  Made by data"

# Forum tag names (must exist in your forum channel)
SOLVED_TAG_NAME = "Solved"
UNSOLVED_TAG_NAME = "Unsolved"   # rename to "Pending" here if you prefer

# ---- Timers (seconds) ----
AUTO_CLOSE_SECONDS = 3600        # after "solved", the post closes (1 hour)
INACTIVITY_SECONDS = 86400       # silence before the check-in card (24 hours)
FOLLOWUP_WAIT_SECONDS = 86400    # wait after the card before auto-solving (24 hours)
CHECK_EVERY_MINUTES = 15         # how often the bot scans posts
# Tip: set the two 86400 values to 60 to test quickly.

# thread_id -> pending auto-close task
close_tasks: dict[int, asyncio.Task] = {}

# thread_id -> (timeout task, the check-in card message)
pending_followups: dict[int, tuple] = {}

intents = discord.Intents.default()


class RSSHelper(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!",
            intents=intents
        )
        self.cmd_mentions = {}

    def cmd(self, name):
        """Clickable command mention like </solved:123>, with a fallback."""
        return self.cmd_mentions.get(name, f"`/{name}`")

    async def setup_hook(self):
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        synced = await self.tree.sync(guild=guild)
        self.cmd_mentions = {c.name: c.mention for c in synced}

        if not inactivity_check.is_running():
            inactivity_check.start()

    async def on_message(self, message):
        # If the member replies, remove the pending check-in card
        if not message.author.bot and isinstance(message.channel, discord.Thread):
            entry = cancel_followup(message.channel.id)
            if entry:
                try:
                    await entry[1].delete()
                except discord.HTTPException:
                    pass

        await self.process_commands(message)

    async def on_ready(self):
        print("--------------------------------")
        print("RSS HELPER")
        print("--------------------------------")
        print(f"Logged in as: {self.user}")
        print(f"Bot ID: {self.user.id}")
        print(f"Connected servers: {len(self.guilds)}")
        print("--------------------------------")


bot = RSSHelper()


# ---------------------------------
# EMBED DESIGN SYSTEM
# ---------------------------------

def make_embed(
    title,
    description=None,
    color=PURPLE,
    fields=None,
    interaction=None
):
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(timezone.utc)
    )

    embed.set_footer(text=FOOTER)

    if interaction and interaction.client.user:
        embed.set_author(
            name="RSS Helper • Support System",
            icon_url=interaction.client.user.display_avatar.url
        )

    if fields:
        for name, value, inline in fields:
            embed.add_field(
                name=name,
                value=value,
                inline=inline
            )

    return embed


def status_card(title, text, color):
    """
    Sapphire-style card: coloured side bar, bold title,
    divider line, then the text underneath. (Needs discord.py 2.6+)
    """
    view = discord.ui.LayoutView()

    container = discord.ui.Container(accent_colour=color)
    container.add_item(discord.ui.TextDisplay(f"### {title}"))
    container.add_item(discord.ui.Separator())
    container.add_item(discord.ui.TextDisplay(text))

    view.add_item(container)
    return view


def solved_card(close_at):
    return status_card(
        "Marked as Solved",
        f"Auto closes <t:{close_at}:R>. "
        f"Use {bot.cmd('unsolve')} to cancel.",
        GREEN
    )


def is_staff(interaction: discord.Interaction):
    if not interaction.guild:
        return False

    if not isinstance(interaction.user, discord.Member):
        return False

    member = interaction.user

    if member.guild_permissions.administrator:
        return True

    if member.guild_permissions.manage_messages:
        return True

    if STAFF_ROLE_ID and any(
        role.id == STAFF_ROLE_ID for role in member.roles
    ):
        return True

    return False


def is_support_post(channel):
    return (
        isinstance(channel, discord.Thread)
        and channel.parent_id == SUPPORT_CHANNEL_ID
    )


# ---------------------------------
# FORUM TAG HELPERS
# ---------------------------------

def find_tag(forum: discord.ForumChannel, name: str):
    return discord.utils.find(
        lambda t: t.name.lower() == name.lower(),
        forum.available_tags
    )


async def set_status(thread: discord.Thread, status: str, **extra):
    """
    Swaps the Solved / Unsolved tag on a forum post.
    status: "solved" or "unsolved". Extra kwargs go to thread.edit().
    """
    forum = thread.parent
    kwargs = dict(extra)

    if isinstance(forum, discord.ForumChannel):
        solved_tag = find_tag(forum, SOLVED_TAG_NAME)
        unsolved_tag = find_tag(forum, UNSOLVED_TAG_NAME)
        target = solved_tag if status == "solved" else unsolved_tag

        if target is None:
            print(f"[TAG WARNING] Tag for '{status}' not found in forum.")
        else:
            status_ids = {t.id for t in (solved_tag, unsolved_tag) if t}
            tags = [t for t in thread.applied_tags if t.id not in status_ids]
            tags.append(target)
            kwargs["applied_tags"] = tags

    if kwargs:
        try:
            await thread.edit(**kwargs)
        except discord.HTTPException as error:
            print(f"[SET STATUS ERROR] {error}")


def has_solved_tag(thread: discord.Thread):
    return any(
        t.name.lower() == SOLVED_TAG_NAME.lower()
        for t in thread.applied_tags
    )


# ---------------------------------
# AUTO-CLOSE HELPERS
# ---------------------------------

async def auto_close(thread: discord.Thread, delay: int):
    try:
        await asyncio.sleep(delay)
        await thread.edit(archived=True, locked=True)
    except asyncio.CancelledError:
        raise
    except discord.HTTPException as error:
        print(f"[AUTO CLOSE ERROR] {error}")
    finally:
        if close_tasks.get(thread.id) is asyncio.current_task():
            close_tasks.pop(thread.id, None)


def start_auto_close(thread: discord.Thread):
    old_task = close_tasks.pop(thread.id, None)
    if old_task:
        old_task.cancel()

    close_tasks[thread.id] = asyncio.create_task(
        auto_close(thread, AUTO_CLOSE_SECONDS)
    )


# ---------------------------------
# INACTIVITY CHECK-IN CARD
# ---------------------------------

def cancel_followup(thread_id: int):
    entry = pending_followups.pop(thread_id, None)
    if entry:
        entry[0].cancel()
    return entry


async def get_thread_owner_id(thread: discord.Thread):
    """Finds who opened the report, from the first message in the post."""
    try:
        starter = await thread.fetch_message(thread.id)
    except discord.HTTPException:
        return None

    if starter.embeds and starter.embeds[0].fields:
        match = re.search(r"`(\d{15,25})`", starter.embeds[0].fields[0].value)
        if match:
            return int(match.group(1))

    return None


class FollowUpRow(discord.ui.ActionRow):
    def __init__(self, thread: discord.Thread, user_id: int):
        super().__init__()
        self.thread = thread
        self.user_id = user_id

    def can_use(self, interaction: discord.Interaction):
        return interaction.user.id == self.user_id or is_staff(interaction)

    @discord.ui.button(
        label="Issue Resolved",
        style=discord.ButtonStyle.success
    )
    async def resolved(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if not self.can_use(interaction):
            await interaction.response.send_message(
                "Only the person who opened this report or staff "
                "can use these buttons.",
                ephemeral=True
            )
            return

        cancel_followup(self.thread.id)
        close_at = int(time.time()) + AUTO_CLOSE_SECONDS

        await interaction.response.edit_message(view=solved_card(close_at))
        await set_status(self.thread, "solved")
        start_auto_close(self.thread)

    @discord.ui.button(
        label="Still need help",
        style=discord.ButtonStyle.danger
    )
    async def still_need_help(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if not self.can_use(interaction):
            await interaction.response.send_message(
                "Only the person who opened this report or staff "
                "can use these buttons.",
                ephemeral=True
            )
            return

        cancel_followup(self.thread.id)

        await interaction.response.edit_message(
            view=status_card(
                "Still Need Help",
                "Thanks for letting us know. "
                "Our staff team will get back to you soon.",
                PURPLE
            )
        )

        if STAFF_ROLE_ID:
            await self.thread.send(
                f"<@&{STAFF_ROLE_ID}> {interaction.user.mention} "
                f"still needs help."
            )


class FollowUpView(discord.ui.LayoutView):
    def __init__(self, thread: discord.Thread, user_id: int):
        super().__init__(timeout=None)

        hours = INACTIVITY_SECONDS // 3600

        container = discord.ui.Container(
            discord.ui.TextDisplay(
                f"Hello <@{user_id}>, it seems like your last message "
                f"was sent more than {hours} hours ago.\n"
                "If we don't hear back from you we'll assume the issue "
                "is resolved and mark your post as solved."
            ),
            discord.ui.Separator(),
            FollowUpRow(thread, user_id)
        )

        self.add_item(container)


async def followup_timeout(thread: discord.Thread, message: discord.Message):
    try:
        await asyncio.sleep(FOLLOWUP_WAIT_SECONDS)
    except asyncio.CancelledError:
        raise

    pending_followups.pop(thread.id, None)

    try:
        close_at = int(time.time()) + AUTO_CLOSE_SECONDS
        await message.edit(view=solved_card(close_at))
        await set_status(thread, "solved")
        start_auto_close(thread)
        print(f"[AUTO SOLVED] Post {thread.id} had no reply")
    except discord.HTTPException as error:
        print(f"[FOLLOWUP TIMEOUT ERROR] {error}")


async def send_followup(thread: discord.Thread, user_id: int):
    message = await thread.send(view=FollowUpView(thread, user_id))

    task = asyncio.create_task(followup_timeout(thread, message))
    pending_followups[thread.id] = (task, message)


@tasks.loop(minutes=CHECK_EVERY_MINUTES)
async def inactivity_check():
    forum = bot.get_channel(SUPPORT_CHANNEL_ID)

    if not isinstance(forum, discord.ForumChannel):
        return

    for thread in list(forum.threads):
        try:
            if thread.archived or thread.locked:
                continue

            if thread.id in pending_followups or thread.id in close_tasks:
                continue

            if has_solved_tag(thread):
                continue

            last = None
            async for message in thread.history(limit=1):
                last = message

            if last is None:
                continue

            # Only follow up when staff replied last.
            # Skip if the bot posted last or the member is waiting on staff.
            if last.author.bot:
                continue

            age = (datetime.now(timezone.utc) - last.created_at).total_seconds()
            if age < INACTIVITY_SECONDS:
                continue

            owner_id = await get_thread_owner_id(thread)
            if not owner_id or last.author.id == owner_id:
                continue

            await send_followup(thread, owner_id)
            print(f"[FOLLOWUP] Check-in sent in post {thread.id}")

        except discord.HTTPException as error:
            print(f"[INACTIVITY ERROR] {error}")


@inactivity_check.before_loop
async def before_inactivity_check():
    await bot.wait_until_ready()


# ---------------------------------
# SUPPORT REQUEST MODAL
# ---------------------------------

class SupportModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="RSS Helper • Bug Report")

        self.subject = discord.ui.TextInput(
            label="Request subject",
            placeholder="What is the bug or problem?",
            max_length=100
        )

        self.details = discord.ui.TextInput(
            label="Describe your issue",
            placeholder="Provide details so our staff can assist you.",
            style=discord.TextStyle.paragraph,
            max_length=1500
        )

        self.add_item(self.subject)
        self.add_item(self.details)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(
            ephemeral=True,
            thinking=True
        )

        if not interaction.guild:
            await interaction.followup.send(
                "Support requests must be created inside the support server.",
                ephemeral=True
            )
            return

        forum = interaction.guild.get_channel(SUPPORT_CHANNEL_ID)

        if forum is None:
            try:
                forum = await interaction.guild.fetch_channel(
                    SUPPORT_CHANNEL_ID
                )
            except discord.HTTPException:
                forum = None

        if not isinstance(forum, discord.ForumChannel):
            await interaction.followup.send(
                "The support channel is not configured correctly. "
                "It must be a forum channel. "
                "Please contact a server administrator.",
                ephemeral=True
            )
            return

        unsolved_tag = find_tag(forum, UNSOLVED_TAG_NAME)

                unsolved_tag = find_tag(forum, UNSOLVED_TAG_NAME)

        if unsolved_tag is None or find_tag(forum, SOLVED_TAG_NAME) is None:
            seen = ", ".join(f"`{t.name}`" for t in forum.available_tags) or "none"
            await interaction.followup.send(
                embed=make_embed(
                    "Forum Tags Missing",
                    (
                        f"The support forum needs two tags named "
                        f"**{SOLVED_TAG_NAME}** and **{UNSOLVED_TAG_NAME}**.\n\n"
                        f"**Forum:** {forum.mention}\n"
                        f"**Tags I can see:** {seen}\n\n"
                        "Please ask an administrator to add them."
                    ),
                    RED
                ),
                ephemeral=True
            )
            return

        request_embed = make_embed(
            "New Support Request",
            "A new support request has been submitted. "
            "Please review the information below.",
            GOLD,
            fields=[
                (
                    "Member",
                    f"{interaction.user.mention}\n"
                    f"`{interaction.user.id}`",
                    True
                ),
                (
                    "Request Status",
                    "🔴 Unsolved",
                    True
                ),
                (
                    "Subject",
                    self.subject.value,
                    False
                ),
                (
                    "Description",
                    self.details.value,
                    False
                )
            ],
            interaction=interaction
        )

        request_embed.set_thumbnail(
            url=interaction.user.display_avatar.url
        )

        try:
            created = await forum.create_thread(
                name=self.subject.value,
                embed=request_embed,
                applied_tags=[unsolved_tag],
                auto_archive_duration=4320
            )
            thread = created.thread

            if STAFF_ROLE_ID:
                await thread.send(
                    content=f"<@&{STAFF_ROLE_ID}> A new support request is waiting."
                )

            success_embed = make_embed(
                "Request Successfully Created",
                (
                    "Your support request has been sent.\n\n"
                    f"**Support Post:** {thread.mention}\n"
                    "**Status:** 🔴 Unsolved\n\n"
                    "Our staff team will assist you when available."
                ),
                GREEN,
                interaction=interaction
            )

            await interaction.followup.send(
                embed=success_embed,
                ephemeral=True
            )

            print(
                f"[SUPPORT] Request created by "
                f"{interaction.user} ({interaction.user.id})"
            )

        except discord.Forbidden:
            await interaction.followup.send(
                embed=make_embed(
                    "Permission Error",
                    (
                        "RSS Helper cannot create the support request.\n\n"
                        "Please ask an administrator to check the bot's "
                        "forum and post permissions."
                    ),
                    RED
                ),
                ephemeral=True
            )

        except discord.HTTPException as error:
            print(f"[SUPPORT ERROR] {error}")

            await interaction.followup.send(
                embed=make_embed(
                    "Request Could Not Be Created",
                    "Discord could not process your request. "
                    "Please try again later.",
                    RED
                ),
                ephemeral=True
            )


# ---------------------------------
# SUPPORT COMMAND
# ---------------------------------

@bot.tree.command(
    name="support",
    description="Create a new support request."
)
async def support(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Please use this command inside the support server.",
            ephemeral=True
        )
        return

    await interaction.response.send_modal(SupportModal())


# ---------------------------------
# MARK AS SOLVED (BUG FIXED)
# ---------------------------------

@bot.tree.command(
    name="solved",
    description="Mark a support request as solved."
)
async def solved(interaction: discord.Interaction):
    if not is_staff(interaction):
        await interaction.response.send_message(
            embed=make_embed(
                "Access Denied",
                "You do not have permission to use this staff command.",
                RED
            ),
            ephemeral=True
        )
        return

    thread = interaction.channel

    if not is_support_post(thread):
        await interaction.response.send_message(
            "This command must be used inside a support post.",
            ephemeral=True
        )
        return

    close_at = int(time.time()) + AUTO_CLOSE_SECONDS

    # Direct response, so Discord shows "X used /solved" above the card
    await interaction.response.send_message(view=solved_card(close_at))

    entry = cancel_followup(thread.id)
    if entry:
        try:
            await entry[1].delete()
        except discord.HTTPException:
            pass

    await set_status(thread, "solved")
    start_auto_close(thread)

    print(
        f"[SOLVED] Post {thread.id} marked solved "
        f"by {interaction.user} ({interaction.user.id})"
    )


# ---------------------------------
# MARK AS UNSOLVED (BUG NOT FIXED)
# ---------------------------------

@bot.tree.command(
    name="unsolve",
    description="Mark a request as not fixed and reopen it."
)
async def unsolve(interaction: discord.Interaction):
    if not is_staff(interaction):
        await interaction.response.send_message(
            embed=make_embed(
                "Access Denied",
                "You do not have permission to use this staff command.",
                RED
            ),
            ephemeral=True
        )
        return

    thread = interaction.channel

    if not is_support_post(thread):
        await interaction.response.send_message(
            "This command must be used inside a support post.",
            ephemeral=True
        )
        return

    task = close_tasks.pop(thread.id, None)
    if task:
        task.cancel()

    entry = cancel_followup(thread.id)
    if entry:
        try:
            await entry[1].delete()
        except discord.HTTPException:
            pass

    card = status_card(
        "Marked as Unsolved",
        "Auto close cancelled. This request is open again.",
        PURPLE
    )

    await interaction.response.send_message(view=card)

    await set_status(thread, "unsolved", archived=False, locked=False)


# ---------------------------------
# PING COMMAND
# ---------------------------------

@bot.tree.command(
    name="ping",
    description="Check whether RSS Helper is responding."
)
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)

    embed = make_embed(
        "RSS Helper • System Status",
        "The bot is online and responding to Discord.",
        GREEN,
        fields=[
            ("Connection", "🟢 Operational", True),
            ("Latency", f"`{latency} ms`", True),
            ("Service", "RSS Helper", True)
        ],
        interaction=interaction
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


# ---------------------------------
# HELP CENTRE
# ---------------------------------

@bot.tree.command(
    name="help",
    description="View RSS Helper commands and information."
)
async def help_command(interaction: discord.Interaction):
    embed = make_embed(
        "RSS Helper • Help Centre",
        (
            "Welcome to the RSS Helper command centre.\n"
            "Below are the commands currently available."
        ),
        PURPLE,
        fields=[
            (
                "Member Commands",
                (
                    "`/support` — Report a bug or ask for help.\n"
                    "`/ping` — Check the bot's status."
                ),
                False
            ),
            (
                "Staff Commands",
                (
                    "`/solved` — The bug is fixed.\n"
                    "`/unsolve` — The bug is not fixed, reopen it."
                ),
                False
            ),
            (
                "Support Information",
                (
                    "Need assistance? Use `/support` to contact "
                    "the support team."
                ),
                False
            )
        ],
        interaction=interaction
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


# ---------------------------------
# ERROR HANDLING
# ---------------------------------

@bot.event
async def on_command_error(ctx, error):
    print(f"[PREFIX COMMAND ERROR] {error}")


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError
):
    print(f"[SLASH COMMAND ERROR] {error}")

    message = (
        "An unexpected error occurred while processing your command."
    )

    try:
        if interaction.response.is_done():
            await interaction.followup.send(
                message,
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                message,
                ephemeral=True
            )
    except discord.HTTPException:
        pass


# ---------------------------------
# START BOT
# ---------------------------------

bot.run(TOKEN)
