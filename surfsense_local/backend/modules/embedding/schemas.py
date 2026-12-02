from pydantic import BaseModel

from modules.embedding.spec import EmbedderSpec


class IndexStats(BaseModel):
    ready_documents: int = 0
    pending_documents: int = 0
    processing_documents: int = 0
    failed_documents: int = 0
    total_documents: int = 0
    indexed_chunks: int = 0
    indexed_vectors: int = 0


class IndexRead(BaseModel):
    """One index: the spec its vectors were made with, and what to call it."""

    name: str
    spec: EmbedderSpec


class EmbeddingIndexRead(BaseModel):
    active: IndexRead | None
    # Always null until changing the model is built; carries its progress then.
    building: IndexRead | None = None
    stats: IndexStats | None = None
