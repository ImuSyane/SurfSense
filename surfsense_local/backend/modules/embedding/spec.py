"""Everything that decides what a vector means.

An index stores a snapshot of this, so a later edit to a manifest entry cannot
change what an existing index's vectors are.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Source(StrEnum):
    CURATED = "curated"
    HUGGINGFACE = "huggingface"
    REMOTE = "remote"


class Identified(StrEnum):
    """How SurfSense knows the model is built to embed."""

    MEASURED = "measured"
    DECLARED = "declared"
    INFERRED = "inferred"
    UNVERIFIED = "unverified"


class Pooling(StrEnum):
    CLS = "cls"
    MEAN = "mean"
    LAST = "last"
    # The build pools inside its own graph and returns one vector per text.
    IN_MODEL = "in_model"


class PinnedFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class EmbedderSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    source: Source
    identified: Identified
    repo: str = Field(min_length=1)
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    weights: PinnedFile | None = None
    tokenizer: PinnedFile | None = None
    connection_id: int | None = None
    model_id: str | None = None
    dimension: int = Field(gt=0)
    pooling: Pooling = Pooling.IN_MODEL
    normalize: bool = True
    query_prefix: str = ""
    document_prefix: str = ""
    max_tokens: int = Field(gt=0)
    semantic_weight: float = Field(gt=0, lt=1)
    # Passages embedded at once; the batch, not the weights, sets peak memory.
    batch: int = Field(default=32, gt=0)

    @model_validator(mode="after")
    def _source_fields(self) -> "EmbedderSpec":
        if self.source is Source.REMOTE:
            if self.connection_id is None or not self.model_id:
                raise ValueError("remote embedder requires connection_id and model_id")
        elif self.revision is None or self.weights is None or self.tokenizer is None:
            raise ValueError("local embedder requires revision, weights and tokenizer")
        return self
