import pytest

pytest.importorskip("chromadb")

import config
from rag.ingest import ingest_directory
from rag.retriever import Retriever, format_context


@pytest.fixture
def client(tmp_path):
    from rag.store import get_client

    return get_client(tmp_path / "chroma")


def test_ingest_then_retrieve(client, fake_embedding):
    count = ingest_directory("orangehrm_docs", config.RAG_DOCS_ORANGEHRM,
                             client=client, embedding_function=fake_embedding)
    assert count > 0

    retriever = Retriever(client=client, embedding_function=fake_embedding)
    chunks = retriever.retrieve("orangehrm_docs", "required fields first name last name add employee", k=3)
    assert len(chunks) == 3
    assert any(c.source == "pim_add_employee.md" for c in chunks)
    assert all(c.source.endswith(".md") for c in chunks)


def test_ingest_is_idempotent(client, fake_embedding):
    first = ingest_directory("orangehrm_docs", config.RAG_DOCS_ORANGEHRM,
                             client=client, embedding_function=fake_embedding)
    second = ingest_directory("orangehrm_docs", config.RAG_DOCS_ORANGEHRM,
                              client=client, embedding_function=fake_embedding)
    assert first == second
    assert client.get_collection("orangehrm_docs", embedding_function=fake_embedding).count() == first


def test_retrieve_missing_collection_returns_empty(client, fake_embedding):
    retriever = Retriever(client=client, embedding_function=fake_embedding)
    assert retriever.retrieve("n_existe_pas", "peu importe") == []


def test_format_context_is_bounded(client, fake_embedding):
    ingest_directory("orangehrm_docs", config.RAG_DOCS_ORANGEHRM,
                     client=client, embedding_function=fake_embedding)
    chunks = Retriever(client=client, embedding_function=fake_embedding).retrieve(
        "orangehrm_docs", "search employee", k=4)
    text = format_context(chunks, max_chars=600)
    assert text.startswith("[1] (") and len(text) <= 900
