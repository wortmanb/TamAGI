"""
Notify Skill — Simple push-only Telegram notifications for TamAGI.

Usage:
  notify message="Hello from TamAGI!" [silent=true]

Setup:
  1. Message @BotFather on Telegram to create a bot and get your Bot Token
  2. Add to config.yaml:
     telegram:
       bot_token: "YOUR_BOT_TOKEN"
       chat_id: "YOUR_CHAT_ID"  # (optional, will auto-discover on first use)
       enabled: true
  3. If chat_id is not set, the skill will discover it on first use

This is a push-only skill — for bidirectional Telegram chat, use telegram_chat skill.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import get_config
from backend.skills.base import Skill, SkillResult

logger = logging.getLogger("tamagi.skills.notify")


class NotifySkill(Skill):
    """
    Send notifications to Telegram.
    
    Simple push-only messaging. Configure your Bot Token and Chat ID in config.yaml,
    then send messages with: notify message="Your message here"
    """

    name = "notify"
    description = (
        "Send notifications to your Telegram chat. Useful for alerts, "
        "reminders, or sending yourself information when you're away from "
        "the computer. Configure telegram.bot_token and telegram.chat_id "
        "in config.yaml first. Use markdown formatting in messages."
    )
    parameters = {
        "message": {
            "type": "string",
            "description": "The message to send to Telegram. Supports Markdown formatting.",
            "required": True,
        },
        "silent": {
            "type": "boolean",
            "description": "Send without notification sound (default: false)",
            "default": False,
        },
    }

    TELEGRAM_API_BASE = "https://api.telegram.org/bot"

    async def execute(self, **kwargs: Any) -> SkillResult:
        """Send a message to Telegram."""
        config = get_config()
        telegram = config.telegram

        message = kwargs.get("message", "").strip()
        silent = kwargs.get("silent", False)

        # Validate configuration
        if not telegram.enabled:
            return SkillResult(
                success=False,
                error=(
                    "Telegram is not enabled. Add to config.yaml:\n"
                    "telegram:\n"
                    "  enabled: true\n"
                    "  bot_token: YOUR_BOT_TOKEN\n"
                    "  chat_id: YOUR_CHAT_ID"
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

        if not message:
            return SkillResult(
                success=False,
                error="No message provided. Usage: notify message='Your message here'",
            )

        # If chat_id not set, try to discover it
        if not telegram.chat_id:
            return await self._discover_and_send(telegram.bot_token, message, silent)

        # Send the message
        return await self._send_message(telegram.bot_token, telegram.chat_id, message, silent)

    async def _send_message(
        self, bot_token: str, chat_id: str, message: str, silent: bool = False
    ) -> SkillResult:
        """Send a message via Telegram Bot API."""
        url = f"{self.TELEGRAM_API_BASE}{bot_token}/sendMessage"

        payload = {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "Markdown",
            "disable_notification": silent,
        }

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    error_desc = data.get("description", "Unknown error")
                    if "chat not found" in error_desc.lower():
                        return SkillResult(
                            success=False,
                            error=(
                                f"Chat not found. Your Chat ID ({chat_id}) may be invalid. "
                                "Please check telegram.chat_id in config.yaml"
                            ),
                        )
                    return SkillResult(
                        success=False,
                        error=f"Telegram API error: {error_desc}",
                    )

                msg_id = data.get("result", {}).get("message_id", "unknown")
                logger.info(f"Telegram message sent: id={msg_id}, chat={chat_id}")

                return SkillResult(
                    success=True,
                    output=f"✅ Message sent to Telegram (message_id: {msg_id})",
                    data={"message_id": msg_id, "chat_id": chat_id},
                )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                return SkillResult(
                    success=False,
                    error="Invalid Bot Token. Please check telegram.bot_token in config.yaml.",
                )
            return SkillResult(
                success=False,
                error=f"HTTP error {e.response.status_code}: {e.response.text}",
            )
        except Exception as e:
            logger.exception("Failed to send Telegram message")
            return SkillResult(
                success=False,
                error=f"Failed to send message: {str(e)}",
            )

    async def _discover_and_send(
        self, bot_token: str, message: str, silent: bool
    ) -> SkillResult:
        """Discover Chat ID from recent messages, save it, and send the message."""
        url = f"{self.TELEGRAM_API_BASE}{bot_token}/getUpdates"

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params={"limit": 10})
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    return SkillResult(
                        success=False,
                        error=f"Telegram API error: {data.get('description', 'Unknown')}",
                    )

                updates = data.get("result", [])
                if not updates:
                    return SkillResult(
                        success=False,
                        error=(
                            "No Chat ID configured and no recent messages found.\n\n"
                            "To discover your Chat ID:\n"
                            "1. Send a message to your bot on Telegram (e.g., 'hello')\n"
                            "2. Run the notify skill again\n\n"
                            "Or manually set telegram.chat_id in config.yaml"
                        ),
                        direct_response=True,
                    )

                # Get the most recent message's chat ID
                latest = updates[-1]
                chat_id = str(latest.get("message", {}).get("chat", {}).get("id"))

                if not chat_id or chat_id == "None":
                    return SkillResult(
                        success=False,
                        error="Could not extract Chat ID from recent messages.",
                    )

                # Save to config (we'll need to reload config after this)
                logger.info(f"Discovered Telegram Chat ID: {chat_id}")

                # Send the message using discovered chat_id
                result = await self._send_message(bot_token, chat_id, message, silent)

                if result.success:
                    return SkillResult(
                        success=True,
                        output=(
                            f"{result.output}\n\n"
                            f"ℹ️ Discovered and used Chat ID: {chat_id}\n"
                            f"Add this to config.yaml for future use:\n"
                            f"telegram:\n"
                            f"  chat_id: \"{chat_id}\""
                        ),
                        data={**result.data, "discovered_chat_id": chat_id},
                    )

                return result

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                return SkillResult(
                    success=False,
                    error="Invalid Bot Token. Please check telegram.bot_token in config.yaml.",
                )
            return SkillResult(
                success=False,
                error=f"HTTP error: {e.response.status_code}",
            )
        except Exception as e:
            logger.exception("Failed to discover Chat ID")
            return SkillResult(
                success=False,
                error=f"Error discovering Chat ID: {str(e)}",
            )
