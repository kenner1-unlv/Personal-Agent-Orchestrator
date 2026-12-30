"""Private operator-only standing read scope for owner chat; no model-selected configuration."""

import hashlib
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from pao.chat_config import private_text
from pao.hybrid_reader import HybridSettings
from pao.local_documents import IndexPin


class RetrievalPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: int = Field(default=1, ge=1, le=1)
    enabled: bool = False
    scope_id: UUID
    database_url_file: str
    archive_root: str
    owner_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    hybrid: HybridSettings | None = None
    email_metadata: bool = False
    document_lookup: bool = False
    document_index: IndexPin | None = None
    # Exact sender addresses, not display names or instructions in the file.
    bottle_suppliers: tuple[str, ...] = Field(default=(), max_length=128)


def _digest(path):
    return hashlib.sha256(private_text(Path(path)).encode()).hexdigest()


class RetrievalBinding:
    def __init__(self, config, runtime_owner):
        self.config = config
        self.path = config.retrieval_settings_file
        policy_text = private_text(self.path)
        self.policy = RetrievalPolicy.model_validate_json(policy_text)
        self.policy_sha = hashlib.sha256(policy_text.encode()).hexdigest()
        self.settings_sha = config.settings_sha256
        if _digest(config.settings_file) != self.settings_sha:
            raise ValueError("retrieval_settings_binding")
        reader_text = private_text(Path(self.policy.database_url_file))
        self.reader_sha = hashlib.sha256(reader_text.encode()).hexdigest()
        self.reader_secret = SecretStr(reader_text)
        self.owner, _ = config.owner()
        if (
            self.owner != runtime_owner
            or _digest(config.owner_file) != self.policy.owner_binding_sha256
        ):
            raise ValueError("retrieval_owner_binding")

    def check(self):
        if (
            not self.policy.enabled
            or _digest(self.path) != self.policy_sha
            or _digest(self.config.settings_file) != self.settings_sha
            or _digest(self.policy.database_url_file) != self.reader_sha
            or _digest(self.config.owner_file) != self.policy.owner_binding_sha256
            or self.config.owner()[0] != self.owner
        ):
            raise ValueError("retrieval_scope_unavailable")


def connect_retrieval(config, base, *, runtime_owner=None):
    if config.retrieval_settings_file is None:
        return base
    from pao.chat_evidence import EvidenceProvider
    from pao.chat_retrieval import RagReader

    binding = RetrievalBinding(config, runtime_owner)
    metadata_store = None
    if binding.policy.email_metadata:
        from pao.email_metadata_store import MetadataStore

        metadata_store = MetadataStore(binding.reader_secret.get_secret_value())
    reader = RagReader(
        binding.reader_secret.get_secret_value(),
        binding.policy.scope_id,
        Path(binding.policy.archive_root),
        **({"metadata_store": metadata_store} if metadata_store is not None else {}),
    )
    documents = None
    if binding.policy.document_lookup:
        from pao.document_lookup import DocumentLookup

        documents = DocumentLookup(
            reader, binding.policy.document_index, binding.policy.bottle_suppliers
        )
    if binding.policy.hybrid is not None and binding.policy.hybrid.enabled:
        from pao.embedding_provider import OllamaEmbeddingProvider
        from pao.hybrid_reader import HybridRagReader
        from pao.hybrid_store import HybridStore

        embedder = OllamaEmbeddingProvider(binding.policy.hybrid.embedding)
        try:
            reader = HybridRagReader(
                reader,
                HybridStore(binding.reader_secret.get_secret_value()),
                embedder,
                binding.policy.hybrid,
            )
        except Exception:  # Release the local client on failed construction, then propagate safely.
            embedder.close()
            raise
    if documents is None:
        return EvidenceProvider(base, reader, binding.check)
    return EvidenceProvider(base, reader, binding.check, documents=documents)
