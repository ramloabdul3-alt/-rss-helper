
import os
import re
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

intents = discord.Intents.default()


class RSSHelper(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!",
            intents=intents
        )

    async def setup_hook(self):
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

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

            # No welcome embed is sent into the support thread.
            # Staff are notified, and the member gets the thread link privately.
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
# REOPEN SUPPORT REQUEST
# ---------------------------------

@bot.tree.command(
    name="unsolve",
    description="Reopen a solved support request."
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

    if not isinstance(interaction.channel, discord.Thread):
        await interaction.response.send_message(
            "This command must be used inside a support thread.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    try:
        await interaction.channel.edit(
            archived=False,
            locked=False
        )

        await interaction.channel.send(
            embed=make_embed(
                "Support Request Reopened",
                (
                    f"This request was reopened by {interaction.user.mention}.\n\n"
                    "The member can continue the conversation here."
                ),
                PURPLE,
                fields=[
                    ("Request Status", "🟡 Pending", True),
                    ("Reopened By", interaction.user.mention, True)
                ]
            )
        )

        await interaction.followup.send(
            embed=make_embed(
                "Request Reopened",
                "The support thread is now open again.",
                GREEN
            ),
            ephemeral=True
        )

    except discord.Forbidden:
        await interaction.followup.send(
            embed=make_embed(
                "Permission Error",
                "I cannot reopen this thread. Check my permissions.",
                RED
            ),
            ephemeral=True
        )

    except discord.HTTPException as error:
        print(f"[UNSOLVE ERROR] {error}")
        await interaction.followup.send(
            "Discord could not reopen this support thread.",
            ephemeral=True
        )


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

    if not isinstance(interaction.channel, discord.Thread):
        await interaction.response.send_message(
            "This command must be used inside a support thread.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    try:
        solved_embed = make_embed(
            "Support Request Solved",
            (
                "This support request has been successfully resolved.\n\n"
                "Thank you for contacting the RSS Helper support team."
            ),
            GREEN,
            fields=[
                (
                    "Resolution Status",
                    "🟢 **SOLVED**",
                    True
                ),
                (
                    "Handled By",
                    interaction.user.mention,
                    True
                ),
                (
                    "Completed",
                    f"<t:{int(datetime.now(timezone.utc).timestamp())}:F>",
                    False
                )
            ],
            interaction=interaction
        )

        solved_embed.set_thumbnail(
            url=bot.user.display_avatar.url
        )

        await interaction.channel.send(embed=solved_embed)

        await interaction.channel.edit(
            archived=True,
            locked=True
        )

        await interaction.followup.send(
            embed=make_embed(
                "Request Closed",
                (
                    "The support request has been marked as solved "
                    "and the thread has been archived."
                ),
                GREEN
            ),
            ephemeral=True
        )

        print(
            f"[SOLVED] Thread {interaction.channel.id} "
            f"resolved by {interaction.user} ({interaction.user.id})"
        )

    except discord.Forbidden:
        await interaction.followup.send(
            embed=make_embed(
                "Permission Error",
                "I cannot close this thread. Check my permissions.",
                RED
            ),
            ephemeral=True
        )

    except discord.HTTPException as error:
        print(f"[SOLVED ERROR] {error}")

        await interaction.followup.send(
            embed=make_embed(
                "Request Could Not Be Closed",
                "Discord could not complete this action. "
                "Please check the thread permissions.",
                RED
            ),
            ephemeral=True
        )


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
                    "`/solved` — Close a solved support request.\n"
                    "`/unsolve` — Reopen a support request."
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
