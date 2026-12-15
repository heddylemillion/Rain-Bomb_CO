"""Lazy local multilingual embeddings; the model is loaded only when documents exist."""

from functools import lru_cache
from typing import TYPE_CHECKING

from app.core.config import get_settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


class EmbeddingError(RuntimeError):
    """The configured local embedding model could not produce an embedding."""


@lru_cache(maxsize=1)
def get_embedding_model() -> "SentenceTransformer":
    settings = get_settings()
    if settings.embedding_provider != "sentence-transformers":
        raise EmbeddingError(f"unsupported embedding provider: {settings.embedding_provider}")
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(settings.embedding_model)
    except (ImportError, OSError, RuntimeError) as error:
        raise EmbeddingError("cannot load the configured local embedding model") from error


def embed_texts(texts: list[str], *, query: bool = False) -> list[list[float]]:
    """Embed text with the multilingual E5 query/passage prefixes."""
    if not texts:
        return []
    prefix = "query: " if query else "passage: "
    model = get_embedding_model()
    try:
        vectors = model.encode(
            [prefix + text for text in texts],
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
    except (OSError, RuntimeError) as error:
        raise EmbeddingError("cannot create local embeddings") from error
    return [[float(value) for value in vector] for vector in vectors]
