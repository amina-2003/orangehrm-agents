"""Accès à la base vectorielle (ChromaDB) : client, fonction d'embedding, collections."""

from __future__ import annotations

import logging

import config

log = logging.getLogger(__name__)


def get_client(path=None):
    """Client ChromaDB persistant (dossier `chroma_db/`, ignoré par Git)."""
    import chromadb

    return chromadb.PersistentClient(path=str(path or config.CHROMA_DIR))


def get_embedding_function(spec: str | None = None):
    """Retourne la fonction d'embedding choisie par `RAG_EMBEDDING`.

    - "default"     : modèle ONNX léger fourni par ChromaDB (pas de PyTorch à installer)
    - "st:<modèle>" : sentence-transformers, ex. "st:paraphrase-multilingual-MiniLM-L12-v2"
    """
    from chromadb.utils import embedding_functions

    spec = spec or config.RAG_EMBEDDING
    if spec == "default":
        return embedding_functions.DefaultEmbeddingFunction()
    if spec.startswith("st:"):
        return embedding_functions.SentenceTransformerEmbeddingFunction(model_name=spec[3:])
    raise ValueError(f"RAG_EMBEDDING inconnu : {spec!r} (attendu : default ou st:<modèle>)")


def get_collection(name: str, *, client=None, embedding_function=None):
    """Ouvre une collection existante (lève une exception si elle n'existe pas)."""
    client = client or get_client()
    return client.get_collection(
        name=name, embedding_function=embedding_function or get_embedding_function()
    )
