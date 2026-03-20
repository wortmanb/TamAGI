"""
Telegram Chat Skill — Bidirectional Telegram conversations for TamAGI.

This skill allows TamAGI to have full conversations over Telegram:
  - Poll for incoming messages from Telegram users
  - Send replies back to the conversation
  - Track conversation state and history
  - Relay messages to/from the TamAGI agent

Usage:
  telegram_chat start    # Start polling for messages
  telegram_chat stop     # Stop polling
  telegram_chat send message="Hello"  # Send a specific reply
  telegram_chat status   # Check polling status and recent messages

Setup:
  1. Configure telegram.bot_token in config.yaml (get from @BotFather)
  2. Start a conversation: telegram_chat start
  3. The skill will auto-discover your chat_id on first use
  4. Send messages to your bot on Telegram, TamAGI will respond
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml

from backend.config import get_config
from backend.skills.base import Skill, SkillResult

logger = logging.getLogger("tamagi.skills.telegram_chat")


@dataclass
class TelegramMessage:
    """Represents a message from Telegram."""
    update_id: int
    chat_id: int
    username: str | None
    text: str
    message_id: int
    timestamp: int = field(default=0)


class TelegramChatSkill(Skill):
    """
    Bidirectional Telegram chat — poll for messages and send replies.
    
    This skill maintains an ongoing conversation with Telegram users.
    It can poll for new messages, send replies, and integrate with
    TamAGI's conversation system.
    """

    name = "telegram_chat"
    description = (
        "Have a conversation over Telegram. Start polling to receive messages "
        "from Telegram users and send replies back. Use 'telegram_chat start' "
        "to begin listening, then chat with your bot on Telegram. "
        "Use 'telegram_chat send' to send specific messages, and "
        "'telegram_chat stop' to end the session."
    )
    parameters = {
        "action": {
            "type": "string",
            "description": (
                "Action to perform: start (begin polling), stop (end polling), "
                "send (send a message), status (check polling state and messages)"
            ),
            "enum": ["start", "stop", "send", "status"],
            "required": True,
        },
        "message": {
            "type": "string",
            "description": "Message text to send (only used with action=send)",
            "default": "",
        },
    }

    TELEGRAM_API_BASE = "https://api.telegram.org/bot"
    
    def __init__(self):
        self._polling_task: asyncio.Task | None = None
        self._is_polling = False
        self._last_update_id = 0
        self._pending_messages: list[TelegramMessage] = []
        self._chat_id: str | None = None

    async def execute(self, **kwargs: Any) -> SkillResult:
        """Execute Telegram chat action."""
        config = get_config()
        telegram = config.telegram

        action = kwargs.get("action", "status")
        message = kwargs.get("message", "").strip()

        # Validate configuration
        if not telegram.enabled:
            return SkillResult(
                success=False,
                error=(
                    "Telegram is not enabled. Add to config.yaml:\n"
                    "telegram:\n"
                    "  enabled: true\n"
                    "  bot_token: YOUR_BOT_TOKEN"
                ),
                direct_response=True,
            )

        if not telegram.bot_token:
            return SkillResult(
                success=False,
                error=(
                    "No Bot Token configured. Get one from @BotFather on Telegram, "
                    "then add telegram.bot_token to config.yaml"
                ),
                direct_response=True,
            )

        self._chat_id = telegram.chat_id
        self._last_update_id = telegram.last_update_id

        if action == "start":
            return await self._start_polling(telegram.bot_token)
        elif action == "stop":
            return await self._stop_polling()
        elif action == "send":
            if not message:
                return SkillResult(
                    success=False,
                    error="No message provided. Usage: telegram_chat action=send message='Your message'",
                )
            return await self._send_message(telegram.bot_token, message)
        elif action == "status":
            return await self._get_status(telegram.bot_token)
        else:
            return SkillResult(
                success=False,
                error=f"Unknown action: {action}. Use start, stop, send, or status.",
            )

    async def _start_polling(self, bot_token: str) -> SkillResult:
        """Start polling for Telegram messages."""
        if self._is_polling:
            return SkillResult(
                success=True,
                output="✅ Telegram chat polling is already running.",
                data={"polling": True},
            )

        # If no chat_id configured, try to discover it first
        if not self._chat_id:
            discovery_result = await self._discover_chat_id(bot_token)
            if not discovery_result:
                return SkillResult(
                    success=False,
                    error=(
                        "No Chat ID configured and no recent messages found.\n\n"
                        "To set up:\n"
                        "1. Send a message to your bot on Telegram (e.g., 'hello')\n"
                        "2. Run 'telegram_chat start' again\n\n"
                        "Or manually set telegram.chat_id in config.yaml"
                    ),
                    direct_response=True,
                )

        # Start polling task
        self._is_polling = True
        self._polling_task = asyncio.create_task(
            self._poll_loop(bot_token),
            name="telegram_polling"
        )

        logger.info(f"Started Telegram polling for chat_id={self._chat_id}")

        return SkillResult(
            success=True,
            output=(
                "🚀 **Telegram Chat Started**\n\n"
                f"Polling for messages from chat_id: {self._chat_id}\n"
                f"Poll interval: {get_config().telegram.poll_interval}s\n\n"
                "You can now:\n"
                "• Send messages to your bot on Telegram\n"
                "• Use 'telegram_chat send' to reply\n"
                "• Use 'telegram_chat status' to check messages\n"
                "• Use 'telegram_chat stop' to end the session"
            ),
            data={
                "polling": True,
                "chat_id": self._chat_id,
                "poll_interval": get_config().telegram.poll_interval,
            },
            direct_response=True,
        )

    async def _stop_polling(self) -> SkillResult:
        """Stop the polling loop."""
        if not self._is_polling:
            return SkillResult(
                success=True,
                output="ℹ️ Telegram chat polling is not running.",
            )

        self._is_polling = False

        if self._polling_task:
            self._polling_task.cancel()
            try:
                await self._polling_task
            except asyncio.CancelledError:
                pass
            self._polling_task = None

        logger.info("Stopped Telegram polling")

        return SkillResult(
            success=True,
            output="🛑 Telegram chat polling stopped.",
        )

    async def _send_message(self, bot_token: str, message: str) -> SkillResult:
        """Send a message to Telegram."""
        if not self._chat_id:
            return SkillResult(
                success=False,
                error=(
                    "No Chat ID configured. Start polling first with 'telegram_chat start' "
                    "or set telegram.chat_id in config.yaml"
                ),
            )

        url = f"{self.TELEGRAM_API_BASE}{bot_token}/sendMessage"
        payload = {
            "chat_id": self._chat_id,
            "text": message,
            "parse_mode": "Markdown",
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    return SkillResult(
                        success=False,
                        error=f"Telegram API error: {data.get('description', 'Unknown')}",
                    )

                msg_id = data.get("result", {}).get("message_id")
                logger.info(f"Telegram reply sent: id={msg_id}")

                return SkillResult(
                    success=True,
                    output=f"✅ Reply sent (message_id: {msg_id})",
                    data={"message_id": msg_id},
                )

        except Exception as e:
            logger.exception("Failed to send Telegram reply")
            return SkillResult(
                success=False,
                error=f"Failed to send: {str(e)}",
            )

    async def _get_status(self, bot_token: str) -> SkillResult:
        """Get current polling status and pending messages."""
        # Check for new messages immediately
        await self._poll_once(bot_token)

        status_lines = [
            "📊 **Telegram Chat Status**",
            "",
            f"Polling: {'🟢 Active' if self._is_polling else '🔴 Stopped'}",
        ]

        if self._chat_id:
            status_lines.append(f"Chat ID: {self._chat_id}")

        if self._pending_messages:
            status_lines.extend([
                "",
                f"**Pending Messages ({len(self._pending_messages)}):**",
            ])
            for msg in self._pending_messages[-5:]:  # Show last 5
                username = f"@{msg.username}" if msg.username else "Unknown"
                preview = msg.text[:50] + "..." if len(msg.text) > 50 else msg.text
                status_lines.append(f"• {username}: {preview}")
        else:
            status_lines.append("\nNo pending messages.")

        return SkillResult(
            success=True,
            output="\n".join(status_lines),
            data={
                "polling": self._is_polling,
                "chat_id": self._chat_id,
                "pending_count": len(self._pending_messages),
                "messages": [self._msg_to_dict(m) for m in self._pending_messages],
            },
            direct_response=True,
        )

    async def _poll_loop(self, bot_token: str) -> None:
        """Background polling loop."""
        poll_interval = get_config().telegram.poll_interval

        while self._is_polling:
            try:
                await self._poll_once(bot_token)
            except Exception as e:
                logger.error(f"Polling error: {e}")

            try:
                await asyncio.sleep(poll_interval)
            except asyncio.CancelledError:
                break

    async def _poll_once(self, bot_token: str) -> None:
        """Poll Telegram getUpdates once and process new messages."""
        url = f"{self.TELEGRAM_API_BASE}{bot_token}/getUpdates"
        params = {"limit": 10}

        if self._last_update_id > 0:
            params["offset"] = self._last_update_id + 1

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    logger.error(f"Telegram API error: {data.get('description')}")
                    return

                updates = data.get("result", [])
                for update in updates:
                    await self._process_update(update)

        except Exception as e:
            logger.error(f"Poll error: {e}")

    async def _process_update(self, update: dict[str, Any]) -> None:
        """Process a single Telegram update."""
        update_id = update.get("update_id", 0)
        if update_id > self._last_update_id:
            self._last_update_id = update_id

        message = update.get("message", {})
        if not message:
            return  # Not a message update (could be callback, etc.)

        chat = message.get("chat", {})
        chat_id = chat.get("id")

        # Filter to configured chat only
        if self._chat_id and str(chat_id) != str(self._chat_id):
            logger.debug(f"Ignoring message from chat {chat_id} (waiting for {self._chat_id})")
            return

        from_user = message.get("from", {})
        username = from_user.get("username") or from_user.get("first_name")

        telegram_msg = TelegramMessage(
            update_id=update_id,
            chat_id=chat_id,
            username=username,
            text=message.get("text", ""),
            message_id=message.get("message_id", 0),
            timestamp=message.get("date", 0),
        )

        self._pending_messages.append(telegram_msg)
        logger.info(f"Received Telegram message from @{username}: {telegram_msg.text[:50]}...")

        # Save last_update_id to config for persistence
        await self._save_last_update_id()

    async def _discover_chat_id(self, bot_token: str) -> str | None:
        """Discover Chat ID from recent messages."""
        url = f"{self.TELEGRAM_API_BASE}{bot_token}/getUpdates"

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params={"limit": 5})
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    return None

                updates = data.get("result", [])
                if not updates:
                    return None

                # Get chat_id from most recent message
                latest = updates[-1]
                chat_id = str(latest.get("message", {}).get("chat", {}).get("id"))

                if chat_id and chat_id != "None":
                    self._chat_id = chat_id
                    # Save to config
                    await self._save_chat_id(chat_id)
                    return chat_id

        except Exception as e:
            logger.error(f"Failed to discover chat_id: {e}")

        return None

    async def _save_chat_id(self, chat_id: str) -> None:
        """Save chat_id to config.yaml."""
        config_path = Path("config.yaml")
        if not config_path.exists():
            return

        try:
            with open(config_path) as f:
                data = yaml.safe_load(f) or {}

            if "telegram" not in data:
                data["telegram"] = {}

            data["telegram"]["chat_id"] = chat_id

            with open(config_path, "w") as f:
                yaml.dump(data, f, default_flow_style=False, sort_keys=False)

            logger.info(f"Saved telegram.chat_id={chat_id} to config.yaml")
        except Exception as e:
            logger.error(f"Failed to save chat_id: {e}")

    async def _save_last_update_id(self) -> None:
        """Save last_update_id to config.yaml."""
        config_path = Path("config.yaml")
        if not config_path.exists():
            return

        try:
            with open(config_path) as f:
                data = yaml.safe_load(f) or {}

            if "telegram" not in data:
                data["telegram"] = {}

            data["telegram"]["last_update_id"] = self._last_update_id

            with open(config_path, "w") as f:
                yaml.dump(data, f, default_flow_style=False, sort_keys=False)
        except Exception as e:
            logger.error(f"Failed to save last_update_id: {e}")

    def _msg_to_dict(self, msg: TelegramMessage) -> dict[str, Any]:
        """Convert TelegramMessage to dict."""
        return {
            "update_id": msg.update_id,
            "chat_id": msg.chat_id,
            "username": msg.username,
            "text": msg.text,
            "message_id": msg.message_id,
            "timestamp": msg.timestamp,
        }
