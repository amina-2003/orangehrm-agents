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


# --------------------------------------------------------------------------- #
# Tests de bout en bout (vrai tsc, vrai Playwright) : ignorés si Node n'est pas prêt
# --------------------------------------------------------------------------- #
import os
import shutil
from pathlib import Path


@pytest.fixture(scope="session")
def e2e_dir():
    """Dossier tests_e2e avec `npm install` fait (E2E_DIR_OVERRIDE pour un autre emplacement)."""
    path = Path(os.environ.get("E2E_DIR_OVERRIDE", config.E2E_DIR))
    if shutil.which("npx") is None or not (path / "node_modules" / "@playwright" / "test").exists():
        pytest.skip("Node / `npm install` dans tests_e2e non disponibles")
    return path


@pytest.fixture(scope="session")
def chromium_path():
    """Navigateur pour Playwright TypeScript : variable PW_EXECUTABLE_PATH, sinon celui de Playwright Python."""
    if os.environ.get("PW_EXECUTABLE_PATH"):
        return os.environ["PW_EXECUTABLE_PATH"]
    return ""   # laisse Playwright utiliser son navigateur installé (npx playwright install chromium)


@pytest.fixture(autouse=True)
def isolated_metrics(tmp_path, monkeypatch):
    """Les tests n'écrivent jamais dans la vraie base de mesures (data/metrics.db)."""
    monkeypatch.setenv("METRICS_DB_PATH", str(tmp_path / "metrics_test.db"))
    monkeypatch.delenv("METRICS_ENABLED", raising=False)