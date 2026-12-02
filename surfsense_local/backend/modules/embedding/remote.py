"""Vectors from an OpenAI-compatible /embeddings endpoint."""

import sqlite3

import httpx
import numpy as np

from modules.egress.service import EgressDeniedError, host_destination
from modules.embedding.spec import EmbedderSpec, Identified, Pooling, Source
from modules.llm.connections.key_headers import key_headers
from shared.config import get_storage_settings
from shared.secrets import decrypt

EMBED_TIMEOUT = httpx.Timeout(120.0, connect=10.0)


def _load_connection_credentials(connection_id: int) -> tuple[str, str | None]:
    """Read-only lookup so retrieve() never opens a second write transaction."""
    db_path = get_storage_settings().database_path
    uri = f"file:{db_path}?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=5.0) as conn:
        row = conn.execute(
            "SELECT base_url, api_key_ciphertext FROM provider_connections WHERE id = ?",
            (connection_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError(
                f"embedding connection {connection_id} no longer exists"
            )
        base_url, ciphertext = str(row[0]), row[1]
        destination = host_destination(base_url)
        if destination is not None:
            allowed = conn.execute(
                "SELECT enabled FROM egress_destinations WHERE destination = ?",
                (destination,),
            ).fetchone()
            if not allowed or not allowed[0]:
                host = destination.removeprefix("host:")
                raise EgressDeniedError(destination, host)
    api_key = decrypt(bytes(ciphertext)) if ciphertext is not None else None
    return base_url.rstrip("/"), api_key


def embed_remote_batch(
    spec: EmbedderSpec, texts: list[str]
) -> list[list[float]]:
    if not texts:
        return []
    assert spec.connection_id is not None and spec.model_id is not None
    base_url, api_key = _load_connection_credentials(spec.connection_id)
    with httpx.Client(
        timeout=EMBED_TIMEOUT,
        headers=key_headers(base_url, api_key),
    ) as client:
        reply = client.post(
            f"{base_url}/embeddings",
            json={"model": spec.model_id, "input": texts},
        )
        reply.raise_for_status()
        payload = reply.json()

    items = sorted(payload["data"], key=lambda item: item.get("index", 0))
    arr = np.array([item["embedding"] for item in items], dtype=np.float32)
    if spec.normalize:
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        arr = arr / norms
    return arr.astype(np.float32).tolist()


def probe_remote_embedder(
    base_url: str,
    api_key: str | None,
    connection_id: int,
    model_id: str,
) -> EmbedderSpec:
    """Embed one probe string to lock the exact output dimension."""
    clean_url = base_url.rstrip("/")
    with httpx.Client(
        timeout=EMBED_TIMEOUT,
        headers=key_headers(clean_url, api_key),
    ) as client:
        reply = client.post(
            f"{clean_url}/embeddings",
            json={"model": model_id, "input": ["probe"]},
        )
        reply.raise_for_status()
        vector = reply.json()["data"][0]["embedding"]
    dimension = len(vector)
    if dimension <= 0:
        raise ValueError(f"{model_id} returned an empty embedding vector")
    return EmbedderSpec(
        id=f"remote:{connection_id}:{model_id}",
        source=Source.REMOTE,
        identified=Identified.DECLARED,
        repo=model_id,
        connection_id=connection_id,
        model_id=model_id,
        dimension=dimension,
        pooling=Pooling.IN_MODEL,
        normalize=True,
        max_tokens=2048,
        semantic_weight=0.75,
        batch=32,
    )
