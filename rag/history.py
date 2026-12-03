"""Historique des réparations : base du RAG de l'Agent 6.

Deux niveaux, avec une seule source de vérité :
- **SQLite** (`data/history.db`) conserve chaque `RepairRecord` : c'est la référence,
  utilisée aussi par l'évaluateur (taux de réparation) ;
- **ChromaDB** (collection `repair_history`) en est un index de recherche : il peut
  être supprimé et reconstruit à tout moment (`reindex`).

L'Agent 6 appelle `similar(erreur)` pour retrouver des réparations passées proches,
par défaut uniquement celles qui ont réussi, et injecte `format_context(...)` dans son prompt.

Usage en ligne de commande :
    python -m rag.history stats
    python -m rag.history list -n 10
    python -m rag.history search "locator button Save not found"
    python -m rag.history reindex
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import config
from rag.store import get_client, get_embedding_function
from schemas import FailureCategory, LocatorChange, RepairRecord

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS repair_records (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id          TEXT    NOT NULL,
    failure_category TEXT    NOT NULL,
    error_message    TEXT    NOT NULL,
    diagnosis        TEXT    NOT NULL,
    changes_json     TEXT    NOT NULL,
    success          INTEGER NOT NULL,
    created_at       TEXT    NOT NULL,
    indexed          INTEGER NOT NULL DEFAULT 0
)
"""


@dataclass(frozen=True)
class SimilarRepair:
    record: RepairRecord
    distance: float  # distance cosinus : plus petite = plus proche


def document_text(record: RepairRecord) -> str:
    """Texte indexé pour un enregistrement (ce sur quoi la recherche porte)."""
    fixes = "; ".join(f"{c.old} -> {c.new}" for c in record.changes) or "none"
    return (f"Category: {record.failure_category.value}\n"
            f"Error: {record.error_message}\n"
            f"Diagnosis: {record.diagnosis}\n"
            f"Fix: {fixes}")


class RepairHistory:
    def __init__(self, db_path: Path | None = None, *, chroma_client=None,
                 embedding_function=None, collection_name: str | None = None):
        self.db_path = Path(db_path or config.HISTORY_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._client = chroma_client
        self._ef = embedding_function
        self._collection_name = collection_name or config.RAG_COLLECTION_HISTORY
        with self._db() as db:
            db.execute(_SCHEMA)

    # -- SQLite ---------------------------------------------------------------
    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _to_record(row: sqlite3.Row) -> RepairRecord:
        return RepairRecord(
            test_id=row["test_id"],
            failure_category=FailureCategory(row["failure_category"]),
            error_message=row["error_message"],
            diagnosis=row["diagnosis"],
            changes=[LocatorChange(**c) for c in json.loads(row["changes_json"])],
            success=bool(row["success"]),
            created_at=row["created_at"],
        )

    def add(self, record: RepairRecord, *, index: bool = True) -> int:
        """Enregistre une réparation. L'indexation vectorielle est tentée, sans jamais
        faire échouer l'écriture SQLite (rattrapage possible avec `reindex_pending`)."""
        with closing(self._db()) as db, db:
            cur = db.execute(
                "INSERT INTO repair_records (test_id, failure_category, error_message, diagnosis,"
                " changes_json, success, created_at) VALUES (?,?,?,?,?,?,?)",
                (record.test_id, record.failure_category.value, record.error_message,
                 record.diagnosis, json.dumps([c.model_dump() for c in record.changes]),
                 int(record.success), record.created_at),
            )
            record_id = cur.lastrowid
        if index:
            self.reindex_pending()
        return record_id

    def all_records(self) -> list[tuple[int, RepairRecord]]:
        with closing(self._db()) as db:
            rows = db.execute("SELECT * FROM repair_records ORDER BY id").fetchall()
        return [(r["id"], self._to_record(r)) for r in rows]

    def stats(self) -> dict:
        """Compteurs utilisables par l'évaluateur et pour la présentation."""
        with closing(self._db()) as db:
            rows = db.execute(
                "SELECT failure_category AS cat, COUNT(*) AS total, SUM(success) AS ok "
                "FROM repair_records GROUP BY failure_category").fetchall()
        by_category = {r["cat"]: {"total": r["total"], "success": r["ok"] or 0} for r in rows}
        total = sum(v["total"] for v in by_category.values())
        ok = sum(v["success"] for v in by_category.values())
        return {"total": total, "success": ok,
                "attempt_success_rate": (ok / total) if total else None,
                "by_category": by_category}

    # -- ChromaDB -------------------------------------------------------------
    def _collection(self):
        if self._client is None:
            self._client = get_client()
        if self._ef is None:
            self._ef = get_embedding_function()
        return self._client.get_or_create_collection(
            name=self._collection_name, embedding_function=self._ef,
            metadata={"hnsw:space": "cosine"})

    def _upsert(self, rows: list[tuple[int, RepairRecord]]) -> None:
        self._collection().upsert(
            ids=[f"repair-{i}" for i, _ in rows],
            documents=[document_text(r) for _, r in rows],
            metadatas=[{"record_id": i, "success": r.success,
                        "failure_category": r.failure_category.value} for i, r in rows],
        )

    def reindex_pending(self) -> int:
        """Indexe les enregistrements pas encore indexés. Retourne leur nombre."""
        with closing(self._db()) as db:
            rows = db.execute("SELECT * FROM repair_records WHERE indexed = 0 ORDER BY id").fetchall()
        if not rows:
            return 0
        batch = [(r["id"], self._to_record(r)) for r in rows]
        try:
            self._upsert(batch)
        except Exception as exc:  # Chroma absent, modèle d'embeddings indisponible...
            log.warning("Indexation vectorielle différée (%s) : relancez `python -m rag.history reindex`", exc)
            return 0
        with closing(self._db()) as db, db:
            db.executemany("UPDATE repair_records SET indexed = 1 WHERE id = ?", [(i,) for i, _ in batch])
        return len(batch)

    def reindex(self) -> int:
        """Reconstruit entièrement l'index à partir de SQLite."""
        client = self._client or get_client()
        self._client = client
        try:
            client.delete_collection(self._collection_name)
        except Exception:
            pass
        with closing(self._db()) as db, db:
            db.execute("UPDATE repair_records SET indexed = 0")
        return self.reindex_pending()

    def similar(self, error_message: str, *, category: FailureCategory | None = None,
                k: int | None = None, only_successful: bool = True) -> list[SimilarRepair]:
        """Réparations passées les plus proches d'une erreur (liste vide si indisponible)."""
        filters = []
        if only_successful:
            filters.append({"success": True})
        if category:
            filters.append({"failure_category": category.value})
        where = None if not filters else filters[0] if len(filters) == 1 else {"$and": filters}

        try:
            result = self._collection().query(
                query_texts=[error_message], n_results=k or config.RAG_TOP_K, where=where)
        except Exception as exc:
            log.warning("Historique indisponible (%s)", exc)
            return []

        ids = [int(m["record_id"]) for m in result["metadatas"][0]]
        distances = result["distances"][0]
        by_id = dict(self.all_records())
        return [SimilarRepair(by_id[i], d) for i, d in zip(ids, distances) if i in by_id]


def format_context(similar: list[SimilarRepair], max_chars: int = 2500) -> str:
    """Met en forme les réparations proches pour le prompt de l'Agent 6."""
    blocks, total = [], 0
    for n, s in enumerate(similar, start=1):
        r = s.record
        fixes = "\n".join(f"    {c.old}  ->  {c.new}" for c in r.changes) or "    (no locator change)"
        block = (f"[{n}] Similar past repair ({'succeeded' if r.success else 'failed'}, "
                 f"cause: {r.failure_category.value})\n  Error: {r.error_message}\n"
                 f"  Diagnosis: {r.diagnosis}\n  Fix:\n{fixes}")
        if total + len(block) > max_chars:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join(blocks)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Historique des réparations")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    p_list = sub.add_parser("list"); p_list.add_argument("-n", type=int, default=10)
    p_search = sub.add_parser("search"); p_search.add_argument("text"); p_search.add_argument("-k", type=int, default=3)
    sub.add_parser("reindex")
    args = parser.parse_args()

    history = RepairHistory()
    if args.cmd == "stats":
        print(json.dumps(history.stats(), indent=2, ensure_ascii=False))
    elif args.cmd == "list":
        for i, r in history.all_records()[-args.n:]:
            print(f"#{i} {r.test_id} [{r.failure_category.value}] {'OK' if r.success else 'KO'} {r.error_message[:80]}")
    elif args.cmd == "search":
        found = history.similar(args.text, k=args.k)
        print(format_context(found) or "Aucun résultat (historique vide ou non indexé)")
    elif args.cmd == "reindex":
        print(f"{history.reindex()} enregistrements indexés")


if __name__ == "__main__":
    main()
