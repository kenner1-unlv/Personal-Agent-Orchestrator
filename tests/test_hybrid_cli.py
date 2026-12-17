"""Synthetic private operator settings and output boundaries; no model/network."""

import json
from pathlib import Path
from uuid import UUID

import pytest

from pao import hybrid_cli as cli
from pao.embedding_provider import EmbeddingSpec
from pao.hybrid_store import candidate_identity


def private(path, text):
    path.write_text(text)
    path.chmod(0o600)
    return path


def test_default_disabled_stops_before_database_or_model(tmp_path, monkeypatch):
    settings = cli.BuildSettings(
        database_url_file=str(tmp_path / "not-readable-dsn"),
        archive_root=str(tmp_path),
        scope_id=UUID(int=2),
        embedding=EmbeddingSpec(digest="a" * 64),
        candidate_file=str(tmp_path / "candidate"),
    )
    path = private(tmp_path / "settings.json", settings.model_dump_json())
    monkeypatch.setattr(cli, "HybridStore", lambda *_: pytest.fail("disabled database"))
    monkeypatch.setattr(cli, "OllamaEmbeddingProvider", lambda *_: pytest.fail("disabled model"))
    with pytest.raises(ValueError, match="hybrid_operator_disabled"):
        cli.run("initialize", path)


def test_reference_is_atomic_private_and_does_not_overwrite_other_scope(tmp_path):
    path = tmp_path / "candidate.json"
    scope = UUID(int=2)
    fp = "a" * 64
    snapshot = "b" * 64
    ref = cli.CandidateReference(
        scope_id=scope,
        snapshot_sha256=snapshot,
        spec_fingerprint=fp,
        candidate_id=candidate_identity(scope, snapshot, fp),
    )
    cli.write_reference(path, ref)
    assert cli.CandidateReference.model_validate_json(path.read_text()) == ref
    assert path.stat().st_mode & 0o077 == 0 if __import__("os").name != "nt" else True
    with pytest.raises(ValueError, match="scope_changed"):
        cli.write_reference(path, ref.model_copy(update={"scope_id": UUID(int=3)}))
    assert cli.CandidateReference.model_validate_json(path.read_text()) == ref


def test_reference_cannot_target_source_or_relative_path(tmp_path):
    ref = cli.CandidateReference(
        scope_id=UUID(int=2),
        snapshot_sha256="a" * 64,
        spec_fingerprint="b" * 64,
        candidate_id="c" * 64,
    )
    for path in (Path("relative.json"), Path(__file__).resolve()):
        with pytest.raises(ValueError):
            cli.write_reference(path, ref)


@pytest.mark.parametrize(
    "argv",
    [
        ["step", "--settings", "/synthetic-private-missing"],
        ["--private-unknown=synthetic-sensitive-value"],
    ],
)
def test_cli_never_prints_paths_or_arbitrary_argument_values(argv, capsys):
    assert cli.main(argv) == 1
    out = capsys.readouterr()
    assert json.loads(out.out) == {"code": "hybrid_operator_failed"} and out.err == ""


def test_source_alias_cannot_overwrite_settings_file(tmp_path):
    path = tmp_path / "settings.json"
    settings = cli.BuildSettings(
        enabled=True,
        database_url_file=str(tmp_path / "missing-dsn"),
        archive_root=str(tmp_path),
        scope_id=UUID(int=2),
        embedding=EmbeddingSpec(digest="a" * 64),
        candidate_file=str(path),
    )
    original = settings.model_dump_json()
    private(path, original)
    with pytest.raises(ValueError, match="reference_path_invalid"):
        cli.run("start", path)
    assert path.read_text() == original


def test_candidate_output_cannot_create_or_replace_original_archive_files(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir(mode=0o700)
    candidate = archive / "original.json"
    scope = UUID(int=2)
    old = cli.CandidateReference(
        scope_id=scope, snapshot_sha256="a" * 64, spec_fingerprint="b" * 64, candidate_id="c" * 64
    )
    original = old.model_dump_json()
    private(candidate, original)
    settings = cli.BuildSettings(
        enabled=True,
        database_url_file=str(tmp_path / "missing-dsn"),
        archive_root=str(archive),
        scope_id=scope,
        embedding=EmbeddingSpec(digest="a" * 64),
        candidate_file=str(candidate),
    )
    path = private(tmp_path / "settings.json", settings.model_dump_json())
    monkeypatch.setattr(cli, "HybridStore", lambda *_: pytest.fail("No DB work before path safety"))
    with pytest.raises(ValueError, match="reference_path_invalid"):
        cli.run("start", path)
    assert candidate.read_text() == original
