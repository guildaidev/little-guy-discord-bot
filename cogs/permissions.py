import os

import discord


def is_staff(user: discord.Member | discord.User) -> bool:
    """Return whether the user has the staff role; False if it isn't configured."""
    staff_role_id = os.getenv("STAFF_ROLE_ID", "")

    if not staff_role_id.isdigit():
        return False

    # A discord.User (such as in a DM) has no roles.
    return any(
        role.id == int(staff_role_id)
        for role in getattr(user, "roles", [])
    )


async def require_staff(interaction: discord.Interaction) -> bool:
    """Return whether the user is staff, replying with a refusal if not."""
    if is_staff(interaction.user):
        return True

    await interaction.response.send_message(
        "This command is only available to staff.",
        ephemeral=True
    )
    return False
