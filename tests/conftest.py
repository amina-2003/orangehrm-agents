"""Fixtures partagées. On importe `schemas` comme module (et non ses classes `Test*`)
pour éviter que pytest tente de collecter `TestRequest` / `TestResult` comme des tests."""

import hashlib
import re

import pytest

import config
import schemas


@pytest.fixture
def exploration():
    return schemas.load_json(schemas.ExplorationResult, config.FIXTURES_DIR / "pim_snapshot.json")


@pytest.fixture
def request_obj():
    return schemas.TestRequest(base_url="http://localhost/orangehrm")


def _embed(text: str, dim: int = 128) -> list[float]:
    """Embedding factice par sac de mots haché : déterministe, sans modèle à télécharger."""
    vec = [0.0] * dim
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


@pytest.fixture
def fake_embedding():
    chromadb = pytest.importorskip("chromadb")

    class FakeEmbedding(chromadb.EmbeddingFunction):
        def __init__(self):
            pass

        def __call__(self, input):
            return [_embed(t) for t in input]

        @staticmethod
        def name():
            return "fake-hash-embedding"

        def get_config(self):
            return {}

        @staticmethod
        def build_from_config(config):
            return FakeEmbedding()

    return FakeEmbedding()
