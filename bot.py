
import os
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1582389088592330782
SUPPORT_CHANNEL_ID = int(os.getenv("SUPPORT_CHANNEL_ID", "0"))
STAFF_ROLE_ID = int(os.getenv("STAFF_ROLE_ID", "0"))

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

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
        print(f"RSS Helper online as {self.user}")
        print(f"Connected to {len(self.guilds)} server(s).")


bot = RSSHelper()


def make_embed(title, description, color=0x8B5CF6):
    embed = discord.Embed(
        title=title,
        description=description,
        color=color
    )
    embed.set_footer(text="RSS Helper • Made by data")
    return embed


def is_staff(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(
        interaction.user, discord.Member
    ):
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


class SupportModal(discord.ui.Modal, title="Create a Support Request"):
    subject = discord.ui.TextInput(
        label="What do you need help with?",
        placeholder="Briefly describe your issue",
        max_length=100
    )

    details = discord.ui.TextInput(
        label="Explain your issue",
        placeholder="Include the details that will help our staff assist you.",
        style=discord.TextStyle.paragraph,
        max_length=1500
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)

        channel = interaction.guild.get_channel(SUPPORT_CHANNEL_ID)

        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send(
                "The support channel isn't configured correctly. "
                "Please contact a server administrator.",
                ephemeral=True
            )
            return

        embed = make_embed(
            "New Support Request",
            (
                f"**Member:** {interaction.user.mention}\n"
                f"**Subject:** {self.subject.value}\n\n"
                f"**Details:**\n{self.details.value}\n\n"
                "**Status:** 🟡 Pending\n\n"
                "A staff member will assist you here."
            ),
            0xF2C879
        )

        try:
            starter = await channel.send(embed=embed)

            thread = await starter.create_thread(
                name=f"support-{interaction.user.name}"[:100],
                auto_archive_duration=1440
            )

            staff_mention = (
                f"<@&{STAFF_ROLE_ID}>"
                if STAFF_ROLE_ID else ""
            )

            await thread.send(
                content=staff_mention,
                embed=make_embed(
                    "Support Request Opened",
                    (
                        f"Hello {interaction.user.mention}!\n\n"
                        "Your support request has been successfully opened.\n\n"
                        "**What happens next?**\n"
                        "Please explain anything else you need help with "
                        "in this thread.\n\n"
                        "When your issue is resolved, a staff member can "
                        "use `/solved` to mark it as solved."
                    ),
                    0x8B5CF6
                )
            )

            await interaction.followup.send(
                f"Your support request has been created: {thread.mention}",
                ephemeral=True
            )

        except discord.Forbidden:
            await interaction.followup.send(
                "I don't have permission to create support threads. "
                "Please contact an administrator.",
                ephemeral=True
            )
        except discord.HTTPException:
            await interaction.followup.send(
                "Discord couldn't create your support request. "
                "Please try again later.",
                ephemeral=True
            )


@bot.tree.command(
    name="support",
    description="Create a new support request."
)
async def support(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the support server.",
            ephemeral=True
        )
        return

    await interaction.response.send_modal(SupportModal())


@bot.tree.command(
    name="unsolve",
    description="Reopen a solved support request."
)
async def unsolve(interaction: discord.Interaction):
    if not is_staff(interaction):
        await interaction.response.send_message(
            "You don't have permission to use this command.",
            ephemeral=True
        )
        return

    if not isinstance(interaction.channel, discord.Thread):
        await interaction.response.send_message(
            "Use this command inside a support thread.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    try:
        await interaction.channel.edit(archived=False, locked=False)

        await interaction.channel.send(
            embed=make_embed(
                "Post Successfully Unsolved",
                (
                    "Please send a message here explaining what you "
                    "still need help with.\n\n"
                    "When the issue is resolved, staff may use "
                    "`/solved` to mark it as solved."
                ),
                0x8B5CF6
            )
        )

        await interaction.followup.send(
            "Support request reopened.",
            ephemeral=True
        )

    except discord.Forbidden:
        await interaction.followup.send(
            "I don't have permission to reopen this thread.",
            ephemeral=True
        )


@bot.tree.command(
    name="solved",
    description="Mark a support request as solved."
)
async def solved(interaction: discord.Interaction):
    if not is_staff(interaction):
        await interaction.response.send_message(
            "You don't have permission to use this command.",
            ephemeral=True
        )
        return

    if not isinstance(interaction.channel, discord.Thread):
        await interaction.response.send_message(
            "Use this command inside a support thread.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    try:
        await interaction.channel.send(
            embed=make_embed(
                "Support Request Solved",
                (
                    "This issue has been marked as solved by "
                    f"{interaction.user.mention}.\n\n"
                    "If you still need help, contact the staff team."
                ),
                0x57F287
            )
        )

        await interaction.channel.edit(
            archived=True,
            locked=True
        )

        await interaction.followup.send(
            "Support request marked as solved.",
            ephemeral=True
        )

    except discord.Forbidden:
        await interaction.followup.send(
            "I don't have permission to close this thread.",
            ephemeral=True
        )


@bot.tree.command(
    name="ping",
    description="Check whether RSS Helper is responding."
)
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)

    await interaction.response.send_message(
        embed=make_embed(
            "RSS Helper is Online",
            (
                "The bot is responding successfully.\n\n"
                f"**Latency:** {latency} ms\n"
                "**Status:** 🟢 Operational"
            ),
            0x57F287
        ),
        ephemeral=True
    )


@bot.tree.command(
    name="help",
    description="See RSS Helper commands."
)
async def help_command(interaction: discord.Interaction):
    embed = make_embed(
        "RSS Helper — Help Centre",
        (
            "**Member Commands**\n"
            "`/support` — Open a support request.\n"
            "`/ping` — Check bot status.\n\n"
            "**Staff Commands**\n"
            "`/unsolve` — Reopen a support request.\n"
            "`/solved` — Mark a request as solved.\n\n"
            "Need assistance? Open a support request "
            "and our staff will help."
        )
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


@bot.event
async def on_command_error(ctx, error):
    print(f"Prefix command error: {error}")


bot.run(TOKEN)
