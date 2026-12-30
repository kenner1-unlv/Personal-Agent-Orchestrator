"""Operator CLI: separate explicit schema installation, pairing and service execution."""

import argparse
import json
import os
import secrets
import signal
import threading
import time
from pathlib import Path

import psycopg

from pao.chat import Conversation
from pao.chat_config import ChatConfig
from pao.chat_rag_config import connect_retrieval
from pao.chat_store import ChatStore
from pao.chat_transport import BoltProvider, BoundaryError, TelegramTransport


def pair(config: ChatConfig, telegram: TelegramTransport):
    if config.owner_file.exists():
        raise ValueError("already_paired")
    code = "PAIR-" + secrets.token_urlsafe(18)
    print("In your bot's PRIVATE chat, send this one-time code (expires in 2 minutes):")
    print(code, flush=True)
    deadline, offset = time.monotonic() + 120, 0
    while time.monotonic() < deadline:
        for update in telegram.updates(offset):
            update_id = update.get("update_id")
            if type(update_id) is not int or not 0 <= update_id < 2**63 - 1:
                continue
            offset = max(offset, update_id + 1)
            message = update.get("message", {})
            if not isinstance(message, dict):
                continue
            sender, chat = message.get("from", {}), message.get("chat", {})
            if (
                not isinstance(sender, dict)
                or not isinstance(chat, dict)
                or message.get("text") != code
                or sender.get("is_bot") is not False
                or type(sender.get("id")) is not int
                or sender["id"] <= 0
                or type(chat.get("id")) is not int
                or chat["id"] <= 0
                or chat.get("type") != "private"
                or any(
                    k in message
                    for k in ("forward_origin", "forward_from", "via_bot", "sender_chat")
                )
            ):
                continue
            # Atomic no-clobber enrollment, with numeric identifiers never printed.
            fd = os.open(config.owner_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {"user_id": sender["id"], "chat_id": chat["id"], "next_offset": update_id + 1},
                    handle,
                )
                handle.flush()
                os.fsync(handle.fileno())
            print("Owner pairing stored privately. No tool permissions granted.", flush=True)
            return
    raise ValueError("pairing_expired")


def serve(store: ChatStore, provider: BoltProvider, telegram: TelegramTransport):
    stopped = threading.Event()
    worker_failed = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stopped.set())
    conversation = Conversation(store, provider, telegram)

    def work():
        try:
            while not stopped.is_set():
                conversation.generate_once()
                if stopped.is_set():
                    break
                conversation.send_once()
                stopped.wait(1)  # Bound outgoing chat rate; no tight retry loops.
        except (psycopg.Error, ValueError, BoundaryError):
            print("chat_worker_failed", flush=True)
            worker_failed.set()
            stopped.set()

    with store.single_poller() as leadership:
        store.recover()
        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        consecutive_failures = 0
        try:
            while not stopped.is_set():
                try:
                    leadership.execute("SELECT 1")
                    leadership.commit()
                    conversation.poll_once()
                    consecutive_failures = 0
                except BoundaryError:
                    consecutive_failures += 1
                    if consecutive_failures >= 5:
                        raise ValueError("poll_retry_budget_exhausted") from None
                    stopped.wait(min(2**consecutive_failures, 30))
        finally:
            stopped.set()
            worker.join(timeout=getattr(provider, "shutdown_timeout_seconds", 65))
    if worker_failed.is_set() or worker.is_alive():
        raise ValueError("chat_worker_failed")


def main():
    parser = argparse.ArgumentParser(description="Owner-only PAO chat; no tool execution")
    parser.add_argument("--settings", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--pair", action="store_true")
    action.add_argument("--install-chat-schema", action="store_true")
    action.add_argument("--run", action="store_true")
    args = parser.parse_args()
    telegram, provider = None, None
    try:
        config = ChatConfig(args.settings)
        if args.pair:
            telegram = TelegramTransport(config.token)
            pair(config, telegram)
            return
        owner, offset = config.owner()
        store = ChatStore(
            config.database().get_secret_value(),
            owner,
            history_turns=config.context.interactive.history_turns,
        )
        if config.automation_settings_file is not None:
            from pao.automation_commands import FilebotCommands

            store.filebot_commands = FilebotCommands(config.automation_settings_file)
        if args.install_chat_schema:
            store.install()
            # Acknowledge the pairing code without storing it as conversation content.
            if offset:
                store.receive({"update_id": offset - 1})
            print("chat_schema_verified", flush=True)
        else:
            provider = BoltProvider(config.base_url, config.model, context=config.context)
            provider = connect_retrieval(config, provider, runtime_owner=owner)
            store.document_lookup_enabled = getattr(provider, "documents", None) is not None
            telegram = TelegramTransport(config.token)
            serve(store, provider, telegram)
    except (OSError, ValueError, KeyError, TypeError, psycopg.Error, BoundaryError):
        raise SystemExit("chat_operation_failed; no credentials or raw errors logged") from None
    finally:
        if telegram:
            telegram.close()
        if provider:
            provider.close()


if __name__ == "__main__":
    main()
