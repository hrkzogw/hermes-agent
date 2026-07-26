"""Telegram inline buttons for email reply-candidate decisions."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from gateway.config import PlatformConfig
from plugins.platforms.telegram.adapter import TelegramAdapter


def _make_adapter() -> TelegramAdapter:
    adapter = TelegramAdapter(PlatformConfig(enabled=True, token="test-token"))
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=42))
    adapter._bot = bot
    return adapter


def _query() -> AsyncMock:
    query = AsyncMock()
    query.data = "mr:skip:123456789abc"
    query.message = MagicMock()
    query.message.chat_id = 12345
    query.message.message_id = 88
    query.message.text = "【mr-123456789abc】Gmail（個人）"
    query.message.chat.type = "private"
    query.message.message_thread_id = None
    query.message.reply_markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("必要", callback_data="mr:need:123456789abc"),
                InlineKeyboardButton("不要", callback_data="mr:skip:123456789abc"),
            ]
        ]
    )
    query.from_user = MagicMock()
    query.from_user.id = "777"
    query.from_user.first_name = "Teacher"
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    return query


def _successful_process() -> AsyncMock:
    process = AsyncMock()
    process.returncode = 0
    process.communicate = AsyncMock(return_value=(b"ok", b""))
    return process


def test_mail_candidate_keyboard_contains_needed_and_unneeded_actions():
    adapter = _make_adapter()
    with patch("plugins.platforms.telegram.adapter.InlineKeyboardButton") as button, patch(
        "plugins.platforms.telegram.adapter.InlineKeyboardMarkup"
    ) as markup:
        keyboard = getattr(adapter, "_email_reply_candidate_keyboard")(
            "候補です\n【mr-123456789abc】Gmail（個人）"
        )

    assert keyboard is markup.return_value
    callbacks = [call.kwargs["callback_data"] for call in button.call_args_list]
    assert callbacks == ["mr:need:123456789abc", "mr:skip:123456789abc"]


def test_send_attaches_mail_candidate_keyboard_and_skips_rich_path():
    adapter = _make_adapter()
    adapter._try_send_rich = AsyncMock()

    result = asyncio.run(
        adapter.send(
            "12345",
            "メール返信候補\n【mr-123456789abc】Gmail（個人）",
        )
    )

    assert result.success is True
    adapter._try_send_rich.assert_not_awaited()
    assert adapter._bot is not None
    kwargs = adapter._bot.send_message.await_args.kwargs
    assert kwargs["reply_markup"] is not None


def test_skip_button_records_feedback_and_removes_keyboard():
    adapter = _make_adapter()
    adapter._is_callback_user_authorized = MagicMock(return_value=True)
    query = _query()

    with patch.object(Path, "exists", return_value=True), patch(
        "plugins.platforms.telegram.adapter.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=_successful_process()),
    ) as spawn:
        asyncio.run(
            getattr(adapter, "_handle_email_reply_triage_callback")(
                query,
                "mr:skip:123456789abc",
                query_chat_id=12345,
                query_chat_type="private",
                query_thread_id=None,
                query_user_name="Teacher",
            )
        )

    assert spawn.await_args is not None
    command = spawn.await_args.args
    assert "feedback" in command
    assert "mr-123456789abc" in command
    assert "no_reply" in command
    query.edit_message_text.assert_awaited_once()
    assert query.edit_message_text.await_args.kwargs["reply_markup"] is None


def test_needed_button_records_feedback_and_dispatches_draft_request():
    adapter = _make_adapter()
    adapter._is_callback_user_authorized = MagicMock(return_value=True)
    adapter.handle_message = AsyncMock()
    query = _query()

    with patch.object(Path, "exists", return_value=True), patch(
        "plugins.platforms.telegram.adapter.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=_successful_process()),
    ):
        asyncio.run(
            getattr(adapter, "_handle_email_reply_triage_callback")(
                query,
                "mr:need:123456789abc",
                query_chat_id=12345,
                query_chat_type="private",
                query_thread_id=None,
                query_user_name="Teacher",
            )
        )

    adapter.handle_message.assert_awaited_once()
    assert adapter.handle_message.await_args is not None
    event = adapter.handle_message.await_args.args[0]
    assert "返信する mr-123456789abc" in event.text
    assert "下書き" in event.text
    assert event.source.user_id == "777"


def test_deciding_one_candidate_preserves_other_candidate_buttons():
    adapter = _make_adapter()
    adapter._is_callback_user_authorized = MagicMock(return_value=True)
    query = _query()
    original_markup = SimpleNamespace(
        inline_keyboard=[
            [
                SimpleNamespace(callback_data="mr:need:123456789abc"),
                SimpleNamespace(callback_data="mr:skip:123456789abc"),
            ],
            [
                SimpleNamespace(callback_data="mr:need:abcdefabcdef"),
                SimpleNamespace(callback_data="mr:skip:abcdefabcdef"),
            ],
        ]
    )
    query.message.reply_markup = original_markup
    with patch(
        "plugins.platforms.telegram.adapter.InlineKeyboardMarkup",
        side_effect=lambda rows: SimpleNamespace(inline_keyboard=rows),
    ):
        remaining_markup = adapter._email_reply_remaining_keyboard(
            SimpleNamespace(reply_markup=original_markup), "123456789abc"
        )
    assert remaining_markup is not None
    remaining_callbacks = [
        button.callback_data
        for row in remaining_markup.inline_keyboard
        for button in row
    ]
    assert remaining_callbacks == [
        "mr:need:abcdefabcdef",
        "mr:skip:abcdefabcdef",
    ]

    with patch.object(
        adapter, "_email_reply_remaining_keyboard", return_value=remaining_markup
    ) as preserve, patch.object(Path, "exists", return_value=True), patch(
        "plugins.platforms.telegram.adapter.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=_successful_process()),
    ):
        asyncio.run(
            getattr(adapter, "_handle_email_reply_triage_callback")(
                query,
                "mr:skip:123456789abc",
                query_chat_id=12345,
                query_chat_type="private",
                query_thread_id=None,
                query_user_name="Teacher",
            )
        )

    remaining = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert remaining is remaining_markup
    preserve.assert_called_once_with(query.message, "123456789abc")


def test_email_reply_callback_denies_unauthorized_user():
    adapter = _make_adapter()
    adapter._is_callback_user_authorized = MagicMock(return_value=False)
    query = _query()

    with patch(
        "plugins.platforms.telegram.adapter.asyncio.create_subprocess_exec",
        new=AsyncMock(),
    ) as spawn:
        asyncio.run(
            getattr(adapter, "_handle_email_reply_triage_callback")(
                query,
                "mr:skip:123456789abc",
                query_chat_id=12345,
                query_chat_type="private",
                query_thread_id=None,
                query_user_name="Teacher",
            )
        )

    spawn.assert_not_awaited()
    query.answer.assert_awaited_once()
