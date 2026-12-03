"""Configuration centrale du projet.

Tous les chemins et paramètres passent par ce module : aucun agent ne doit
écrire de chemin ou d'URL en dur. Les valeurs sensibles viennent du fichier
`.env` (jamais commité).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# --------------------------------------------------------------------------- #
# Chemins
# --------------------------------------------------------------------------- #
ROOT_DIR = Path(__file__).resolve().parent

load_dotenv(ROOT_DIR / ".env")

ARTIFACTS_DIR = ROOT_DIR / "artifacts"          # snapshots, traces, rapports JSON
GENERATED_DIR = ROOT_DIR / "generated_tests"    # fichiers .spec.ts produits
FIXTURES_DIR = ROOT_DIR / "fixtures"            # données d'exemple pour les tests
DATA_DIR = ROOT_DIR / "data"                    # historique SQLite
E2E_DIR = ROOT_DIR / "tests_e2e"                # projet Playwright TypeScript
RAG_DIR = ROOT_DIR / "rag"
CHROMA_DIR = ROOT_DIR / "chroma_db"             # base vectorielle (ignorée par Git)
RAG_DOCS_DIR = RAG_DIR / "docs"                 # documents sources à indexer
RAG_DOCS_ORANGEHRM = RAG_DOCS_DIR / "orangehrm"     # corpus Agent 2
RAG_DOCS_PLAYWRIGHT = RAG_DOCS_DIR / "playwright"   # corpus Agent 3
SCREENSHOTS_DIR = ARTIFACTS_DIR / "screenshots"     # captures de l'Agent 1

# Fichiers d'échange entre agents (un par maillon du flux)
SNAPSHOT_PATH = ARTIFACTS_DIR / "pim_snapshot.json"        # Agent 1 -> Agent 2
INTENTS_PATH = ARTIFACTS_DIR / "test_intents.json"         # Agent 2 -> Agent 3
VALIDATION_PATH = ARTIFACTS_DIR / "validation_report.json" # Agent 4
RESULTS_PATH = ARTIFACTS_DIR / "test_results.json"         # Agent 5
METRICS_PATH = ARTIFACTS_DIR / "metrics.json"              # Évaluateur
HISTORY_DB_PATH = DATA_DIR / "history.db"                  # SQLite

# --------------------------------------------------------------------------- #
# OrangeHRM
# --------------------------------------------------------------------------- #
ORANGEHRM_URL = os.getenv("ORANGEHRM_URL", "http://localhost/orangehrm").rstrip("/")
ORANGEHRM_USER = os.getenv("ORANGEHRM_USER", "")
ORANGEHRM_PASSWORD = os.getenv("ORANGEHRM_PASSWORD", "")

LOGIN_URL = f"{ORANGEHRM_URL}/web/index.php/auth/login"
PIM_LIST_URL = f"{ORANGEHRM_URL}/web/index.php/pim/viewEmployeeList"

# --------------------------------------------------------------------------- #
# LLM
# --------------------------------------------------------------------------- #
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()  # anthropic | openai
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")          # à fixer ensemble dans le binôme
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")    # API compatible OpenAI (Ollama, Mistral, Gemini...)
# Ollama
OLLAMA_BASE_URL = os.getenv(
    "OLLAMA_BASE_URL",
    "http://localhost:11434"
)
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "4096"))

# --------------------------------------------------------------------------- #
# RAG
# --------------------------------------------------------------------------- #
RAG_ENABLED = os.getenv("RAG_ENABLED", "true").lower() == "true"  # pour comparer avec/sans RAG
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "4"))
RAG_EMBEDDING = os.getenv("RAG_EMBEDDING", "default")  # "default" ou "st:<nom-du-modèle>"
RAG_COLLECTION_ORANGEHRM = "orangehrm_docs"
RAG_COLLECTION_PLAYWRIGHT = "playwright_docs"
RAG_COLLECTION_HISTORY = "repair_history"

# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
MAX_REPAIR_ATTEMPTS = int(os.getenv("MAX_REPAIR_ATTEMPTS", "2"))  # limite de reprises
TEST_TIMEOUT_MS = int(os.getenv("TEST_TIMEOUT_MS", "30000"))

# --------------------------------------------------------------------------- #
# Agent 1 (exploration)
# --------------------------------------------------------------------------- #
EXPLORER_HEADLESS = os.getenv("EXPLORER_HEADLESS", "true").lower() == "true"
EXPLORER_TIMEOUT_MS = int(os.getenv("EXPLORER_TIMEOUT_MS", "60000"))


# --------------------------------------------------------------------------- #
# Utilitaires
# --------------------------------------------------------------------------- #
def ensure_dirs() -> None:
    """Crée les dossiers de travail s'ils n'existent pas."""
    for d in (ARTIFACTS_DIR, SCREENSHOTS_DIR, GENERATED_DIR, FIXTURES_DIR, DATA_DIR,
              RAG_DOCS_ORANGEHRM, RAG_DOCS_PLAYWRIGHT):
        d.mkdir(parents=True, exist_ok=True)


def require_credentials() -> None:
    """Arrête le programme si les identifiants OrangeHRM sont absents du .env."""
    if not ORANGEHRM_USER or not ORANGEHRM_PASSWORD:
        raise SystemExit(
            "ORANGEHRM_USER et ORANGEHRM_PASSWORD doivent être définis dans .env"
        )


def require_llm() -> None:
    """Arrête le programme si la configuration du LLM est incomplète."""
    
    if LLM_PROVIDER == "anthropic" and not LLM_API_KEY:
        raise SystemExit("LLM_API_KEY est obligatoire pour Anthropic")

    if LLM_PROVIDER == "openai" and not LLM_API_KEY and not LLM_BASE_URL:
        raise SystemExit(
            "LLM_API_KEY ou LLM_BASE_URL doit être défini pour OpenAI"
        )

    if LLM_PROVIDER == "ollama" and not OLLAMA_BASE_URL:
        raise SystemExit("OLLAMA_BASE_URL doit être défini pour Ollama")

if __name__ == "__main__":
    # Affichage de contrôle : python config.py
    ensure_dirs()
    print("ROOT_DIR      :", ROOT_DIR)
    print("ORANGEHRM_URL :", ORANGEHRM_URL)
    print("Utilisateur   :", ORANGEHRM_USER or "(non défini)")
    print("Mot de passe  :", "défini" if ORANGEHRM_PASSWORD else "(non défini)")
    print("LLM           :", LLM_PROVIDER, "/", LLM_MODEL or "(modèle non défini)")
    print("Clé LLM       :", "définie" if LLM_API_KEY else "(non définie)")
    print("RAG activé    :", RAG_ENABLED)
