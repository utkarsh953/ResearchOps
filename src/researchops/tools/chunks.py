# src/researchops/tools/chunks.py  (Week 3)
import logging
from collections.abc import Callable, Iterable
from functools import lru_cache

import numpy as np
from pydantic import BaseModel

log = logging.getLogger(__name__)


class Chunk(BaseModel):
    chunk_id: str        # "S3#2" = source 3, chunk 2
    source_id: int
    url: str
    text: str


def chunk_text(text: str, size: int = 800, overlap: int = 150) -> list[str]:
    """Fixed-size chunks; the overlap keeps a fact that sits on a boundary intact."""
    if len(text) <= size:
        return [text] if text.strip() else []
    step = size - overlap
    return [text[i:i + size] for i in range(0, len(text) - overlap, step)]


# An embedder turns texts into vectors. Real one (needs a one-time model download):
#   from fastembed import TextEmbedding
#   _model = TextEmbedding("BAAI/bge-small-en-v1.5")        # 384 numbers per text
#   def embed(texts): return np.array(list(_model.embed(list(texts))))
Embedder = Callable[[Iterable[str]], np.ndarray]


def top_k(claim: str, chunks: list[Chunk], embed: Embedder, k: int = 3) -> list[Chunk]:
    """Return the k chunks whose meaning is closest to the claim (cosine similarity)."""
    if not chunks:
        return []
    vecs = np.asarray(embed([claim] + [c.text for c in chunks]), dtype=float)
    q, docs = vecs[0], vecs[1:]
    norms = np.linalg.norm(docs, axis=1) * np.linalg.norm(q) + 1e-12
    scores = docs @ q / norms
    return [chunks[i] for i in np.argsort(-scores)[:k]]


@lru_cache
def fastembed_embedder() -> Embedder:
    """The real embedder: small local model, no API cost (downloads ~70 MB once)."""
    from fastembed import TextEmbedding
    # Not in S3.3: say what is happening; the first time this downloads the model.
    log.info("loading embedding model BAAI/bge-small-en-v1.5 (first run downloads ~70 MB)")
    model = TextEmbedding("BAAI/bge-small-en-v1.5")
    return lambda texts: np.array(list(model.embed(list(texts))))
