"""Initial owner-only conversation engine. No tool execution or approval bypass."""

from pao.chat_store import ChatStore
from pao.chat_transport import (
    BoltProvider,
    BoundaryError,
    RetryLater,
    TelegramTransport,
    diagnostic_code,
)


class Conversation:
    def __init__(self, store: ChatStore, provider: BoltProvider, telegram: TelegramTransport):
        self.store, self.provider, self.telegram = store, provider, telegram

    def poll_once(self):
        updates = self.telegram.updates(self.store.offset())
        # Telegram update IDs are monotonic within the returned batch; do not trust wire ordering.
        valid = [
            u
            for u in updates
            if type(u.get("update_id")) is int and 0 <= u["update_id"] < 2**63 - 1
        ]
        for update in sorted(valid, key=lambda u: u["update_id"]):
            self.store.receive(update)

    def generate_once(self) -> bool:
        job = self.store.claim()
        if job is None:
            return False
        try:
            history = self.store.history(job["update_id"])
            request = getattr(self.provider, "source_request", None)
            reference = (
                {"source_reference": self.store.source_reference(job["update_id"])}
                if callable(request) and request(history[-1]["content"])
                else {}
            )
            answer = self.provider.reply(history, **reference)
        except BoundaryError:
            answer = "The local model could not complete this message. No actions were performed."
        # A pause during inference changes the state so this result cannot become an outgoing reply.
        options = {"attempt": job["model_attempts"]}
        if callable(getattr(self.provider, "authorize_delivery", None)):
            options["evidence"] = True
        return self.store.finish(job["update_id"], answer, **options)

    def send_once(self) -> bool:
        message = self.store.outgoing()
        if message is None:
            return False
        guard = getattr(self.provider, "authorize_delivery", None)
        kind = message.get("kind", "chat")
        if kind != "control" and (kind == "evidence" or guard is not None):
            try:
                allowed = guard is not None and guard(message["reply"]) is True
            except Exception:  # noqa: BLE001 -- known pre-network rejection, no private errors.
                allowed = False
            if not allowed:
                self.store.reject_delivery(message["update_id"])
                return True
        visible = message["reply"]
        display = getattr(self.provider, "display_reply", None)
        if kind != "control" and callable(display):
            try:
                visible = display(visible)
            except Exception:  # noqa: BLE001 -- a display failure is known PRE-network, never replay.
                self.store.reject_delivery(message["update_id"])
                return True
        try:
            receipt = self.telegram.send(self.store.owner.chat_id, visible)
        except RetryLater as exc:
            # A valid 429 explicitly means not accepted; only this path permits bounded retry.
            self.store.rate_limited(message["update_id"], exc.seconds)
        except BoundaryError as error:
            print("chat_send_uncertain code=" + diagnostic_code(error), flush=True)
            self.store.delivered(message["update_id"], None)
        else:
            self.store.delivered(message["update_id"], receipt)
        return True
