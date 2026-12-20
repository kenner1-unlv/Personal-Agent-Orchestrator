import json
import os

import pytest

from pao.agent_permissions import initialize, provision


def test_provision_once_uses_hidden_input_and_retains_private_profile(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "runtime"
    initialize(root)
    monkeypatch.setattr("pao.agent_permissions.sys.stdin.isatty", lambda: True)
    answers = iter(["synthetic-owner", "synthetic-password"])
    monkeypatch.setattr("pao.agent_permissions.getpass.getpass", lambda _: next(answers))
    handle = provision(root, "distill_x5")
    p = root / "secrets" / (handle + ".json")
    data = json.loads(p.read_text())
    assert data["automatic_signin_allowed"] is True
    assert data["values"]["password"] == "synthetic-password"
    profile = root / "browser-profiles" / handle
    assert data["path"] == str(profile) and profile.is_dir()
    initialize(root)  # does not erase the provisioned credentials/profile or activate grants
    assert p.exists() and profile.exists()
    assert json.loads((root / "grants.json").read_text()) == []
    if os.name != "nt":
        assert p.stat().st_mode & 0o077 == 0
        assert profile.stat().st_mode & 0o077 == 0
    assert capsys.readouterr() == ("", "")


def test_noninteractive_secret_input_rejected_without_prompt(tmp_path, monkeypatch):
    root = tmp_path / "runtime"
    initialize(root)
    monkeypatch.setattr("pao.agent_permissions.sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("pao.agent_permissions.getpass.getpass", lambda _: pytest.fail("no prompt"))
    with pytest.raises(ValueError, match="interactive_terminal"):
        provision(root, "park_street")
    assert not (root / "secrets").exists()
