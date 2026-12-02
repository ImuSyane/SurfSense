"""What finishing onboarding fixes as the library's embedder."""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from modules.embedding.active import active_index
from modules.embedding.bundled import BGE
from modules.embedding.lock import lock_index
from modules.embedding.remote import probe_remote_embedder
from modules.llm.catalog.local.dependencies import get_local_catalog
from modules.llm.catalog.local.engines.onnxruntime.spec import spec_for
from modules.llm.catalog.local.manifest import load_local_manifest
from modules.llm.connections.router import allowed_connection


def lock_chosen(session: Session, model_id: str | None) -> None:
    """The curated or remote embedder onboarding chose, or bge when it chose none.

    Once locked, the same choice again is a no-op and any other is refused:
    changing the embedder is a re-embed, which is not built.
    """
    chosen = model_id or BGE.id
    active = active_index(session)
    if active is not None:
        if model_id is not None and active.spec.id != chosen:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"{active.spec.id} is already this library's embedding model",
            )
        return
    if chosen == BGE.id:
        lock_index(session, BGE)
        return
    if chosen.startswith("remote:"):
        parts = chosen.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].strip():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "remote embedding model must be remote:<connection_id>:<model_id>",
            )
        conn = allowed_connection(session, int(parts[1]))
        try:
            spec = probe_remote_embedder(
                conn.base_url, conn.api_key, conn.id, parts[2].strip()
            )
        except Exception as error:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"remote embedding probe failed: {error}",
            ) from error
        lock_index(session, spec)
        return
    picked = get_local_catalog().onnxruntime.installed_spec(chosen)
    if picked is not None:
        lock_index(session, picked)
        return
    model = next(
        (
            m
            for m in load_local_manifest().models
            if m.id == chosen and m.embedding is not None
        ),
        None,
    )
    if model is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"no curated embedding model named {chosen}",
        )
    if not get_local_catalog().onnxruntime.holds(chosen):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{chosen} has not finished downloading"
        )
    lock_index(session, spec_for(model))
