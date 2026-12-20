import os
import re
import time
import asyncio
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
from datetime import datetime, timezone

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1582389088592330782
SUPPORT_CHANNEL_ID = int(os.getenv("SUPPORT_CHANNEL_ID", "0"))
STAFF_ROLE_ID = int(os.getenv("STAFF_ROLE_ID", "0"))

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

# RSS Helper branding
PURPLE = 0x8B5CF6
GOLD = 0xF2C879
GREEN = 0x57F287
RED = 0xED4245

FOOTER = "RSS Helper  •  Made by data"

# How long after /solved the thread auto-closes (seconds)
AUTO_CLOSE_SECONDS = 3600  # 1 hour. Use 86400 for 24 hours.

# thread_id -> pending auto-close task
close_tasks: dict[int, asyncio.Task] = {}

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
    divider line, then the text underneath.
    (Needs discord.py 2.6+)
    """
    view = discord.ui.LayoutView()

    container = discord.ui.Container(accent_colour=color)
    container.add_item(discord.ui.TextDisplay(f"### {title}"))
    container.add_item(discord.ui.Separator())
    container.add_item(discord.ui.TextDisplay(text))

    view.add_item(container)
    return view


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


def clean_name(name):
    name = re.sub(r"[^a-zA-Z0-9-]", "-", name.lower())
    name = re.sub(r"-+", "-", name).strip("-")
    return name[:70] or "member"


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


# ---------------------------------
# SUPPORT REQUEST MODAL
# ---------------------------------

class SupportModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="RSS Helper • Support Request")

        self.subject = discord.ui.TextInput(
            label="Request subject",
            placeholder="What do you need help with?",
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

        channel = interaction.guild.get_channel(SUPPORT_CHANNEL_ID)

        if channel is None:
            try:
                channel = await interaction.guild.fetch_channel(
                    SUPPORT_CHANNEL_ID
                )
            except discord.HTTPException:
                channel = None

        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send(
                "The support channel is not configured correctly. "
                "Please contact a server administrator.",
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
                    "🟡 Pending",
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
            starter = await channel.send(embed=request_embed)

            thread = await starter.create_thread(
                name=f"support-{clean_name(interaction.user.name)}",
                auto_archive_duration=1440
            )

            staff_mention = (
                f"<@&{STAFF_ROLE_ID}>"
                if STAFF_ROLE_ID else None
            )

            if staff_mention:
                await thread.send(
                    content=f"{staff_mention} A new support request is waiting."
                )

            success_embed = make_embed(
                "Request Successfully Created",
                (
                    "Your support request has been sent.\n\n"
                    f"**Support Thread:** {thread.mention}\n"
                    "**Status:** 🟡 Pending\n\n"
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
                        "channel and thread permissions."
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
# MARK SUPPORT REQUEST AS SOLVED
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

    if not isinstance(thread, discord.Thread):
        await interaction.response.send_message(
            "This command must be used inside a support thread.",
            ephemeral=True
        )
        return

    close_at = int(time.time()) + AUTO_CLOSE_SECONDS

    card = status_card(
        "Marked as Solved",
        f"Auto closes <t:{close_at}:R>. "
        f"Use {bot.cmd('unsolve')} to cancel.",
        GREEN
    )

    # Direct response, so Discord shows "X used /solved" above the card
    await interaction.response.send_message(view=card)

    old_task = close_tasks.pop(thread.id, None)
    if old_task:
        old_task.cancel()

    close_tasks[thread.id] = asyncio.create_task(
        auto_close(thread, AUTO_CLOSE_SECONDS)
    )

    print(
        f"[SOLVED] Thread {thread.id} marked solved "
        f"by {interaction.user} ({interaction.user.id})"
    )


# ---------------------------------
# CANCEL AUTO-CLOSE / REOPEN
# ---------------------------------

@bot.tree.command(
    name="unsolve",
    description="Cancel the auto close and reopen a support request."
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

    if not isinstance(thread, discord.Thread):
        await interaction.response.send_message(
            "This command must be used inside a support thread.",
            ephemeral=True
        )
        return

    task = close_tasks.pop(thread.id, None)
    if task:
        task.cancel()

    card = status_card(
        "Marked as Unsolved",
        "Auto close cancelled. This request is open again.",
        PURPLE
    )

    await interaction.response.send_message(view=card)

    try:
        await thread.edit(archived=False, locked=False)
    except discord.HTTPException as error:
        print(f"[UNSOLVE ERROR] {error}")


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
                    "`/support` — Create a support request.\n"
                    "`/ping` — Check the bot's status."
                ),
                False
            ),
            (
                "Staff Commands",
                (
                    "`/solved` — Mark a request as solved.\n"
                    "`/unsolve` — Cancel auto close and reopen."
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
