from fastapi import APIRouter
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from api.dependencies import SessionDep, transact
from modules.chunks.models import Chunk
from modules.documents.models import Document, DocumentStatus
from modules.embedding.active import active_index
from modules.embedding.schemas import EmbeddingIndexRead, IndexRead, IndexStats
from modules.embedding.vector_table import checked
from modules.llm.catalog.local.manifest import load_local_manifest

router = APIRouter(prefix="/embedding", tags=["embedding"])


@router.get(
    "/index",
    response_model=EmbeddingIndexRead,
    summary="Read which embedding model the library is built with and its index progress",
)
async def read_index(session: SessionDep) -> EmbeddingIndexRead:
    return await transact(session, _read)


def _read(session: Session) -> EmbeddingIndexRead:
    index = active_index(session)
    if index is None:
        return EmbeddingIndexRead(active=None)
    names = {m.id: m.name for m in load_local_manifest().models}
    counts = dict(
        session.execute(
            select(Document.status, func.count()).group_by(Document.status)
        ).all()
    )
    ready = int(counts.get(DocumentStatus.READY, 0))
    pending = int(counts.get(DocumentStatus.PENDING, 0))
    processing = int(counts.get(DocumentStatus.PROCESSING, 0))
    failed = int(counts.get(DocumentStatus.FAILED, 0))
    chunks = int(session.scalar(select(func.count()).select_from(Chunk)) or 0)
    vectors = int(
        session.scalar(text(f"SELECT COUNT(*) FROM {checked(index.vector_table)}"))
        or 0
    )
    return EmbeddingIndexRead(
        active=IndexRead(
            name=names.get(index.spec.id, index.spec.repo), spec=index.spec
        ),
        stats=IndexStats(
            ready_documents=ready,
            pending_documents=pending,
            processing_documents=processing,
            failed_documents=failed,
            total_documents=ready + pending + processing + failed,
            indexed_chunks=chunks,
            indexed_vectors=vectors,
        ),
    )
