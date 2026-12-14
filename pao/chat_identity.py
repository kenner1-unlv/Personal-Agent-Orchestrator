"""Owner identity checks precede model use and storage of any message body."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Owner:
    user_id: int
    chat_id: int

    def __post_init__(self):
        if (
            type(self.user_id) is not int
            or type(self.chat_id) is not int
            or self.user_id <= 0
            or self.chat_id <= 0
        ):
            raise ValueError("Explicit private owner IDs required")

    def text(self, update: dict) -> str | None:
        message = update.get("message")
        if not isinstance(message, dict):
            return None
        sender, chat = message.get("from"), message.get("chat")
        if not isinstance(sender, dict) or not isinstance(chat, dict):
            return None
        if (
            type(sender.get("id")) is not int
            or sender["id"] != self.user_id
            or sender.get("is_bot") is not False
            or type(chat.get("id")) is not int
            or chat["id"] != self.chat_id
            or chat.get("type") != "private"
            or any(
                key in message
                for key in (
                    "forward_origin",
                    "forward_from",
                    "forward_sender_name",
                    "sender_chat",
                    "via_bot",
                    "business_connection_id",
                )
            )
        ):
            return None
        text = message.get("text")
        return text if isinstance(text, str) and 0 < len(text.strip()) <= 4000 else None
