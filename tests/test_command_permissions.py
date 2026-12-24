import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

STAFF_ROLE_ID = 100
CATEGORY_ID = 200
LOG_CHANNEL_ID = 300
TICKET_CHANNEL_ID = 400
OPENER_ID = 500
OTHER_ID = 501
STAFF_ID = 502
OLD_MESSAGE_ID = 600
NEW_MESSAGE_ID = 601

ROLE_ENV = {
    f"{name}_ROLE_ID": str(number)
    for number, name in enumerate(
        ("RED", "ORANGE", "YELLOW", "GREEN", "BLUE", "PURPLE", "VERIFIED"),
        start=1,
    )
}

# cogs.roles reads these at import.
with patch.dict(os.environ, ROLE_ENV):
    from cogs.roles import Roles
    from cogs.tickets import Tickets


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("STAFF_ROLE_ID", str(STAFF_ROLE_ID))
    monkeypatch.setenv("TICKET_CATEGORY_ID", str(CATEGORY_ID))
    monkeypatch.setenv("TICKET_LOG_CHANNEL_ID", str(LOG_CHANNEL_ID))


def make_user(user_id, *role_ids):
    user = MagicMock(spec=discord.Member)
    user.id = user_id
    user.mention = f"<@{user_id}>"
    user.roles = [SimpleNamespace(id=role_id) for role_id in role_ids]
    return user


def staff():
    return make_user(STAFF_ID, 1, STAFF_ROLE_ID)


def opener():
    return make_user(OPENER_ID, 1)


def other_member():
    return make_user(OTHER_ID, 1)


def make_channel(
    channel_type=discord.TextChannel,
    channel_id=TICKET_CHANNEL_ID,
    category_id=CATEGORY_ID,
    topic=str(OPENER_ID),
):
    async def history(**kwargs):
        yield SimpleNamespace(author="opener", clean_content="Please help")
        yield SimpleNamespace(author="staff", clean_content="All fixed")

    channel = MagicMock(spec=channel_type)
    channel.id = channel_id
    channel.name = "ticket-opener"
    channel.category_id = category_id
    channel.topic = topic
    channel.history = history
    channel.delete = AsyncMock()
    return channel


def make_interaction(user, channel=None):
    interaction = MagicMock()
    interaction.user = user
    interaction.channel = channel
    interaction.response.send_message = AsyncMock()
    interaction.original_response = AsyncMock(
        return_value=SimpleNamespace(
            id=NEW_MESSAGE_ID, add_reaction=AsyncMock()
        )
    )
    interaction.guild.get_channel.return_value.send = AsyncMock()
    return interaction


def close_ticket(user, channel):
    """Run /ticket close and return the interaction and the log channel."""
    interaction = make_interaction(user, channel)
    cog = Tickets(MagicMock())
    asyncio.run(Tickets.close.callback(cog, interaction, "Resolved"))
    return interaction, interaction.guild.get_channel.return_value


def assert_refused(interaction, text):
    interaction.response.send_message.assert_awaited_once()
    call = interaction.response.send_message.await_args
    assert call.args and text in call.args[0]
    assert call.kwargs == {"ephemeral": True}


def assert_close_refused(user, channel, text):
    interaction, log_channel = close_ticket(user, channel)
    log_channel.send.assert_not_awaited()
    channel.delete.assert_not_awaited()
    assert_refused(interaction, text)


@pytest.mark.parametrize("make_closer", [staff, opener])
def test_staff_and_opener_can_close_ticket(make_closer):
    user = make_closer()
    channel = make_channel()

    interaction, log_channel = close_ticket(user, channel)

    interaction.guild.get_channel.assert_called_once_with(LOG_CHANNEL_ID)
    log_channel.send.assert_awaited_once()
    sent = log_channel.send.await_args.kwargs
    assert sent["file"].filename == "ticket-opener.txt"
    assert sent["file"].fp.read() == (
        b"opener: Please help\nstaff: All fixed\n"
    )
    assert sent["embed"].description == "Resolved"
    assert [field.value for field in sent["embed"].fields] == [
        user.mention,
        f"<@{OPENER_ID}>",
    ]
    channel.delete.assert_awaited_once_with()


def test_other_member_cannot_close_ticket():
    assert_close_refused(other_member(), make_channel(), "Only staff or")


@pytest.mark.parametrize("make_closer", [staff, opener, other_member])
@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"category_id": 999}, id="other-category"),
        pytest.param({"category_id": None}, id="no-category"),
        pytest.param({"topic": None}, id="no-topic"),
        pytest.param({"topic": ""}, id="empty-topic"),
        pytest.param({"topic": "Staff chat"}, id="non-numeric-topic"),
        pytest.param({"channel_id": LOG_CHANNEL_ID}, id="log-channel"),
        pytest.param({"channel_type": discord.Thread}, id="thread"),
        pytest.param({"channel_type": discord.VoiceChannel}, id="voice"),
    ],
)
def test_close_refuses_channels_that_are_not_tickets(make_closer, overrides):
    assert_close_refused(
        make_closer(), make_channel(**overrides), "in a ticket channel"
    )


def test_close_refuses_staff_when_staff_role_is_unset(monkeypatch):
    monkeypatch.delenv("STAFF_ROLE_ID")
    assert_close_refused(staff(), make_channel(), "Only staff or")


@pytest.mark.parametrize("make_closer", [staff, opener])
def test_close_refuses_when_ticket_category_is_unset(monkeypatch, make_closer):
    monkeypatch.delenv("TICKET_CATEGORY_ID")
    assert_close_refused(make_closer(), make_channel(), "in a ticket channel")


def test_ticket_panel_refuses_non_staff():
    interaction = make_interaction(other_member())
    asyncio.run(Tickets.panel.callback(Tickets(MagicMock()), interaction))
    assert_refused(interaction, "only available to staff")


def test_ticket_panel_works_for_staff():
    async def run():
        # The panel's View needs a running event loop.
        await Tickets.panel.callback(Tickets(MagicMock()), interaction)

    interaction = make_interaction(staff())
    asyncio.run(run())

    interaction.response.send_message.assert_awaited_once()
    sent = interaction.response.send_message.await_args.kwargs
    assert sent["embed"].title == "Help Desk"
    assert [item.custom_id for item in sent["view"].children] == ["open_ticket"]


ROLE_COMMANDS = pytest.mark.parametrize(
    "command, attribute, reactions",
    [
        pytest.param(Roles.panel, "color_message_id", 6, id="panel"),
        pytest.param(Roles.verify, "verify_message_id", 1, id="verify"),
    ],
)


@pytest.fixture
def roles_cog(monkeypatch):
    monkeypatch.setenv("COLOR_ROLE_MESSAGE_ID", str(OLD_MESSAGE_ID))
    monkeypatch.setenv("VERIFY_MESSAGE_ID", str(OLD_MESSAGE_ID))
    return Roles(MagicMock())


@ROLE_COMMANDS
def test_roles_commands_refuse_non_staff(
    roles_cog, command, attribute, reactions
):
    interaction = make_interaction(other_member())
    asyncio.run(command.callback(roles_cog, interaction))

    assert getattr(roles_cog, attribute) == OLD_MESSAGE_ID
    interaction.original_response.assert_not_awaited()
    assert_refused(interaction, "only available to staff")


@ROLE_COMMANDS
def test_roles_commands_work_for_staff(
    roles_cog, command, attribute, reactions
):
    interaction = make_interaction(staff())
    asyncio.run(command.callback(roles_cog, interaction))

    interaction.response.send_message.assert_awaited_once()
    assert "embed" in interaction.response.send_message.await_args.kwargs
    assert getattr(roles_cog, attribute) == NEW_MESSAGE_ID
    message = interaction.original_response.return_value
    assert message.add_reaction.await_count == reactions
