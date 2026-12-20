"""Read owner-controlled private files; never serialize credentials into diagnostics."""

import hashlib
import json
import os
import stat
import tomllib
from pathlib import Path

from pydantic import SecretStr

from pao.chat_identity import Owner
from pao.context import ContextSettings

SOURCE_ROOT = Path(__file__).resolve().parents[1]


def in_source_tree(path: Path) -> bool:
    resolved = path.resolve()
    if resolved == SOURCE_ROOT or SOURCE_ROOT in resolved.parents:
        return True
    # Installed wheels live in site-packages, not the original checkout. Detect source ancestry
    # as well so packaging cannot accidentally make a checkout a permissible secrets location.
    return any(
        (parent / ".git").exists()
        or ((parent / "pyproject.toml").is_file() and (parent / "pao").is_dir())
        for parent in (resolved, *resolved.parents)
    )


def private_text(path: Path) -> str:
    path = path.expanduser()
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("private_file_required")
    resolved = path.resolve()
    if in_source_tree(resolved):
        raise ValueError("private_file_outside_source_required")
    # Validate the descriptor we read, not a separate path stat susceptible to replacement.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 16_384:
            raise ValueError("invalid_private_file")
        if os.name != "nt" and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("private_file_permissions")
        value = handle.read(16_385)
    if len(value) > 16_384:
        raise ValueError("private_file_too_large")
    return value.strip()


class ChatConfig:
    def __init__(self, path: Path):
        settings_text = private_text(path)
        data = tomllib.loads(settings_text)
        self.settings_sha256 = hashlib.sha256(settings_text.encode()).hexdigest()
        required = {"token_file", "database_url_file", "owner_file", "base_url", "model"}
        if not required <= set(data) or set(data) - required - {
            "inference",
            "retrieval_settings_file",
            "automation_settings_file",
        }:
            raise ValueError("invalid_chat_settings")
        if any(not isinstance(data[key], str) or not data[key] for key in required):
            raise ValueError("invalid_chat_settings")
        self.context = ContextSettings.model_validate(data.get("inference", {}))
        self.settings_file = path
        self.automation_settings_file = None
        if "automation_settings_file" in data:
            value = data["automation_settings_file"]
            if not isinstance(value, str) or not value:
                raise ValueError("invalid_automation_settings")
            self.automation_settings_file = Path(value).expanduser()
        self.retrieval_settings_file = None
        if "retrieval_settings_file" in data:
            value = data["retrieval_settings_file"]
            if not isinstance(value, str) or not value:
                raise ValueError("invalid_retrieval_settings")
            self.retrieval_settings_file = Path(value).expanduser()
        self.token = SecretStr(private_text(Path(data["token_file"])))
        token = self.token.get_secret_value()
        # Restrict token syntax so it cannot change the fixed API URL path or host.
        prefix, separator, suffix = token.partition(":")
        if (
            not separator
            or not prefix.isascii()
            or not prefix.isdecimal()
            or not 20 <= len(suffix) <= 128
            or any(
                c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
                for c in suffix
            )
        ):
            raise ValueError("invalid_token_file")
        self.database_url_file = Path(data["database_url_file"])
        self.owner_file = Path(data["owner_file"]).expanduser()
        if (
            not self.owner_file.is_absolute()
            or self.owner_file.is_symlink()
            or in_source_tree(self.owner_file)
        ):
            raise ValueError("invalid_owner_file")
        self.base_url, self.model = data["base_url"], data["model"]

    def owner(self) -> tuple[Owner, int]:
        data = json.loads(private_text(self.owner_file))
        if set(data) != {"user_id", "chat_id", "next_offset"}:
            raise ValueError("invalid_owner_file")
        offset = data["next_offset"]
        if type(offset) is not int or not 0 <= offset < 2**63:
            raise ValueError("invalid_owner_offset")
        return Owner(data["user_id"], data["chat_id"]), offset

    def database(self) -> SecretStr:
        return SecretStr(private_text(self.database_url_file))
