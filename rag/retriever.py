"""Récupération de passages pertinents (côté lecture du RAG).

Les agents 2, 3 et 6 l'utilisent pour enrichir leur prompt. Si la base est
absente ou vide, la récupération retourne une liste vide au lieu de planter :
l'agent continue sans contexte, et la traçabilité (`rag_sources`) reste vide.

Usage en ligne de commande (diagnostic) :
    python -m rag.retriever "required fields add employee" --collection orangehrm_docs
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass

import config
from rag.store import get_client, get_embedding_function

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievedChunk:
    text: str
    source: str
    heading: str
    distance: float  # distance cosinus : plus petite = plus proche

    @property
    def label(self) -> str:
        return f"{self.source} > {self.heading}" if self.heading else self.source


class Retriever:
    def __init__(self, *, client=None, embedding_function=None):
        self._client = client
        self._embedding_function = embedding_function

    def _collection(self, name: str):
        if self._client is None:
            self._client = get_client()
        if self._embedding_function is None:
            self._embedding_function = get_embedding_function()
        return self._client.get_collection(name=name, embedding_function=self._embedding_function)

    def retrieve(self, collection: str, query: str, k: int | None = None) -> list[RetrievedChunk]:
        """Retourne les `k` passages les plus proches de `query` (liste vide si indisponible)."""
        k = k or config.RAG_TOP_K
        try:
            result = self._collection(collection).query(query_texts=[query], n_results=k)
        except Exception as exc:  # base absente, collection vide, dépendance manquante...
            log.warning("RAG indisponible pour %r (%s) : lancez `python -m rag.ingest`",
                        collection, exc)
            return []

        documents = result["documents"][0]
        metadatas = result["metadatas"][0]
        distances = result["distances"][0]
        return [
            RetrievedChunk(text=d, source=m.get("source", ""), heading=m.get("heading", ""),
                           distance=float(dist))
            for d, m, dist in zip(documents, metadatas, distances)
        ]


def format_context(chunks: list[RetrievedChunk], max_chars: int = 3500) -> str:
    """Met en forme les passages pour un prompt, en bornant la taille totale."""
    blocks, total = [], 0
    for i, chunk in enumerate(chunks, start=1):
        block = f"[{i}] ({chunk.label})\n{chunk.text}"
        if total + len(block) > max_chars:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join(blocks)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Interroge la base vectorielle")
    parser.add_argument("query")
    parser.add_argument("--collection", default=config.RAG_COLLECTION_ORANGEHRM)
    parser.add_argument("-k", type=int, default=config.RAG_TOP_K)
    args = parser.parse_args()
    chunks = Retriever().retrieve(args.collection, args.query, args.k)
    if not chunks:
        raise SystemExit("Aucun résultat (collection vide ou non indexée ?)")
    for chunk in chunks:
        print(f"--- {chunk.label}  (distance {chunk.distance:.3f})")
        print(chunk.text[:400], "\n")


if __name__ == "__main__":
    main()
