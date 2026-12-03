"""Ingestion des documents dans la base vectorielle.

Usage :
    python -m rag.ingest                 # indexe tous les corpus
    python -m rag.ingest --only orangehrm_docs

L'ingestion est idempotente : une collection est recréée à chaque exécution.
Le corpus de l'Agent 6 (`repair_history`) est alimenté à part, après les échecs réels.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import config
from rag.chunking import split_markdown
from rag.store import get_client, get_embedding_function

log = logging.getLogger(__name__)

CORPORA: dict[str, Path] = {
    config.RAG_COLLECTION_ORANGEHRM: config.RAG_DOCS_ORANGEHRM,
    config.RAG_COLLECTION_PLAYWRIGHT: config.RAG_DOCS_PLAYWRIGHT,
}


def ingest_directory(collection_name: str, directory: Path, *, client=None,
                     embedding_function=None) -> int:
    """Indexe tous les fichiers .md d'un dossier. Retourne le nombre de passages."""
    client = client or get_client()
    embedding_function = embedding_function or get_embedding_function()

    chunks = []
    for path in sorted(Path(directory).glob("*.md")):
        chunks.extend(split_markdown(path.read_text(encoding="utf-8"), source=path.name))

    try:
        client.delete_collection(collection_name)
    except Exception:  # la collection n'existait pas encore
        pass
    collection = client.create_collection(
        name=collection_name,
        embedding_function=embedding_function,
        metadata={"hnsw:space": "cosine"},
    )
    if chunks:
        collection.add(
            ids=[c.id for c in chunks],
            documents=[c.text for c in chunks],
            metadatas=[{"source": c.source, "heading": c.heading} for c in chunks],
        )
    log.info("%s : %d passages indexés depuis %s", collection_name, len(chunks), directory)
    return len(chunks)


def ingest_all(only: str | None = None, *, client=None, embedding_function=None) -> dict[str, int]:
    config.ensure_dirs()
    client = client or get_client()
    embedding_function = embedding_function or get_embedding_function()
    report = {}
    for name, directory in CORPORA.items():
        if only and name != only:
            continue
        report[name] = ingest_directory(
            name, directory, client=client, embedding_function=embedding_function
        )
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Indexe les documents du RAG")
    parser.add_argument("--only", choices=list(CORPORA), help="indexer une seule collection")
    args = parser.parse_args()
    report = ingest_all(args.only)
    for name, count in report.items():
        print(f"{name} : {count} passages")
    if not any(report.values()):
        raise SystemExit("Aucun passage indexé : vérifiez le contenu de rag/docs/")


if __name__ == "__main__":
    main()
