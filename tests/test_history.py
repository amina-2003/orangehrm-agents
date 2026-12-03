import pytest

pytest.importorskip("chromadb")

import schemas
from rag.history import RepairHistory, format_context


def record(error, *, ok=True, cat="locator_obsolete", old="getByRole('button', { name: 'Save' })",
           new="getByRole('button', { name: 'Enregistrer' })", test_id="T1"):
    return schemas.RepairRecord(
        test_id=test_id, failure_category=schemas.FailureCategory(cat), error_message=error,
        diagnosis="Le libellé du bouton a changé", success=ok,
        changes=[schemas.LocatorChange(old=old, new=new)] if old else [])


@pytest.fixture
def history(tmp_path, fake_embedding):
    from rag.store import get_client

    return RepairHistory(tmp_path / "history.db", chroma_client=get_client(tmp_path / "chroma"),
                         embedding_function=fake_embedding)


def test_add_and_read_back(history):
    rid = history.add(record("locator button Save not found"))
    (stored_id, rec), = history.all_records()
    assert stored_id == rid and rec.test_id == "T1" and rec.success
    assert rec.changes[0].new.endswith("'Enregistrer' })")


def test_similar_returns_closest_successful_repair(history):
    history.add(record("locator button Save not found"))
    history.add(record("timeout waiting for table rows to load", cat="timing", old="", new=""))
    found = history.similar("button Save locator not found", k=2)
    assert found[0].record.failure_category == schemas.FailureCategory.LOCATOR_OBSOLETE


def test_failed_repairs_excluded_by_default(history):
    history.add(record("locator button Save not found", ok=False))
    assert history.similar("locator button Save not found") == []
    assert len(history.similar("locator button Save not found", only_successful=False)) == 1


def test_category_filter(history):
    history.add(record("locator button Save not found"))
    history.add(record("timeout waiting for rows", cat="timing", old="", new=""))
    found = history.similar("not found", category=schemas.FailureCategory.TIMING, k=5)
    assert [f.record.failure_category for f in found] == [schemas.FailureCategory.TIMING]


def test_stats(history):
    history.add(record("e1"))
    history.add(record("e2", ok=False))
    history.add(record("e3", cat="timing", old="", new=""))
    s = history.stats()
    assert s["total"] == 3 and s["success"] == 2 and s["attempt_success_rate"] == pytest.approx(2 / 3)
    assert s["by_category"]["locator_obsolete"] == {"total": 2, "success": 1}


def test_stats_empty(history):
    assert history.stats()["attempt_success_rate"] is None


def test_reindex_rebuilds_index_from_sqlite(history):
    history.add(record("locator button Save not found"))
    history._client.delete_collection(history._collection_name)      # on perd l'index vectoriel
    assert history.similar("locator button Save not found") == []
    assert history.reindex() == 1                                      # SQLite reste la référence
    assert len(history.similar("locator button Save not found")) == 1


def test_sqlite_write_survives_index_failure(tmp_path):
    class Broken:
        def __call__(self, input):
            raise RuntimeError("modèle indisponible")

    h = RepairHistory(tmp_path / "h.db", chroma_client=object(), embedding_function=Broken())
    h.add(record("locator button Save not found"))        # ne lève pas d'exception
    assert len(h.all_records()) == 1
    assert h.similar("anything") == []                    # dégradation silencieuse


def test_format_context(history):
    history.add(record("locator button Save not found"))
    text = format_context(history.similar("button Save not found"))
    assert "succeeded" in text and "'Enregistrer'" in text
    assert format_context([]) == ""
