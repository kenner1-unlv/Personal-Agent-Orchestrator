import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from pao.chat_config import private_text
from pao.chat_runner import pair, serve


def test_pairing_uses_one_time_code_not_phone_and_refuses_forwarded_code(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr("pao.chat_runner.secrets.token_urlsafe", lambda _: "synthetic-code")
    owner_file = tmp_path / "owner.json"

    class Telegram:
        def updates(self, offset):
            message = {
                "text": "PAIR-synthetic-code",
                "from": {"id": 101, "is_bot": False},
                "chat": {"id": 202, "type": "private"},
            }
            return [
                {"update_id": 3, "message": {**message, "forward_origin": {}}},
                {"update_id": 4, "message": message},
            ]

    config = SimpleNamespace(owner_file=owner_file)
    pair(config, Telegram())
    assert json.loads(owner_file.read_text()) == {"user_id": 101, "chat_id": 202, "next_offset": 5}
    assert "101" not in capsys.readouterr().out
    with pytest.raises(ValueError, match="already_paired"):
        pair(config, Telegram())


def test_private_files_cannot_be_in_source_or_symlinks(tmp_path):
    with pytest.raises(ValueError):
        private_text(Path("relative-token"))
    with pytest.raises(ValueError):
        private_text(Path(__file__).resolve())
    private = tmp_path / "synthetic.txt"
    private.write_text("synthetic value")
    private.chmod(0o600)
    assert private_text(private) == "synthetic value"


def test_private_file_size_is_bounded(tmp_path):
    private = tmp_path / "large.txt"
    private.write_text("x" * 16385)
    private.chmod(0o600)
    with pytest.raises(ValueError):
        private_text(private)


def test_packaged_code_still_rejects_private_files_inside_another_checkout(tmp_path):
    checkout = tmp_path / "source"
    checkout.mkdir()
    (checkout / ".git").mkdir()
    private = checkout / "synthetic.txt"
    private.write_text("synthetic value")
    private.chmod(0o600)
    with pytest.raises(ValueError, match="outside_source"):
        private_text(private)


def test_worker_failure_is_not_a_successful_service_exit(monkeypatch):
    monkeypatch.setattr("pao.chat_runner.signal.signal", lambda *_: None)

    class Store:
        @contextmanager
        def single_poller(self):
            yield SimpleNamespace(execute=lambda *_: None, commit=lambda: None)

        def recover(self):
            pass

        def claim(self):
            raise ValueError("synthetic database failure")

        def offset(self):
            return 0

    telegram = SimpleNamespace(updates=lambda _: [])
    with pytest.raises(ValueError, match="chat_worker_failed"):
        serve(Store(), None, telegram)
