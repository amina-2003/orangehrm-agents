"""Suivi de la consommation des agents : appels LLM, tokens, durées, erreurs.

Les mesures sont écrites dans une base SQLite (`data/metrics.db`) que Grafana lit
(voir `grafana/`). Principes :

- **Jamais bloquant** : une erreur d'écriture est journalisée puis ignorée, le pipeline continue.
- **Pas de contenu** : on enregistre des compteurs et des durées, jamais les prompts ni les réponses.
- **Attribution sans toucher aux agents** : l'orchestrateur enveloppe chaque agent (`instrument`) ;
  l'agent courant est mémorisé dans une variable de contexte, que `llm.py` lit pour
  attribuer chaque appel LLM au bon agent.

Réglages (variables d'environnement, valeurs par défaut entre parenthèses) :
    METRICS_ENABLED (true)   METRICS_DB_PATH (data/metrics.db)
    LLM_PRICE_IN_PER_MTOK (0)   LLM_PRICE_OUT_PER_MTOK (0)   <- prix par million de tokens
"""

from __future__ import annotations

import contextvars
import dataclasses
import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import config

log = logging.getLogger(__name__)

AGENT_NAMES = {"explore": "explorer", "analyze": "analyst", "generate": "generator", "validate": "validator",
               "execute": "executor", "repair": "repairer", "evaluate": "evaluator"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT 'run', started_at REAL NOT NULL, ended_at REAL,
    rag_enabled INTEGER, provider TEXT, model TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts REAL NOT NULL, agent TEXT NOT NULL,
    provider TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER, estimated INTEGER DEFAULT 0,
    duration_ms INTEGER, success INTEGER, attempt INTEGER DEFAULT 0, error TEXT, est_cost REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts REAL NOT NULL, agent TEXT NOT NULL,
    duration_ms INTEGER, success INTEGER, items INTEGER, error TEXT);
CREATE INDEX IF NOT EXISTS idx_calls_run ON llm_calls(run_id);
CREATE INDEX IF NOT EXISTS idx_calls_ts ON llm_calls(ts);
CREATE INDEX IF NOT EXISTS idx_agent_runs_run ON agent_runs(run_id);
"""

_run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("metrics_run_id", default=None)
_agent: contextvars.ContextVar[str] = contextvars.ContextVar("metrics_agent", default="unknown")
_attempt: contextvars.ContextVar[int] = contextvars.ContextVar("metrics_attempt", default=0)
_adhoc: dict[str, str] = {}          # chemin de base -> run implicite (appel hors pipeline)
_initialized: set[str] = set()


# --------------------------------------------------------------------------- #
# Réglages et base
# --------------------------------------------------------------------------- #
def _setting(name: str, default):
    value = os.getenv(name)
    if value is None or value == "":
        value = getattr(config, name, None)
    return default if value in (None, "") else value


def enabled() -> bool:
    return str(_setting("METRICS_ENABLED", "true")).lower() not in ("0", "false", "no")


def db_path() -> Path:
    return Path(_setting("METRICS_DB_PATH", config.DATA_DIR / "metrics.db"))


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    if str(path) not in _initialized:
        db.executescript(_SCHEMA)
        _initialized.add(str(path))
    return db


def _safe(function):
    """Décorateur : une panne de mesure ne doit jamais casser le pipeline."""
    def wrapper(*args, **kwargs):
        if not enabled():
            return None
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            log.warning("Mesures ignorées (%s: %s)", type(exc).__name__, exc)
            return None
    wrapper.__name__ = function.__name__
    wrapper.__doc__ = function.__doc__
    return wrapper


# --------------------------------------------------------------------------- #
# Exécutions (une par lancement du pipeline)
# --------------------------------------------------------------------------- #
@_safe
def start_run(label: str = "run", *, rag_enabled: bool | None = None) -> str:
    run_id = uuid.uuid4().hex[:12]
    with closing_db() as db:
        db.execute("INSERT INTO runs (run_id, label, started_at, rag_enabled, provider, model, status) "
                   "VALUES (?,?,?,?,?,?,'running')",
                   (run_id, label, time.time(), None if rag_enabled is None else int(rag_enabled),
                    getattr(config, "LLM_PROVIDER", None), getattr(config, "LLM_MODEL", None)))
    return run_id


@_safe
def end_run(run_id: str | None, status: str) -> None:
    if run_id:
        with closing_db() as db:
            db.execute("UPDATE runs SET ended_at = ?, status = ? WHERE run_id = ?", (time.time(), status, run_id))


@contextmanager
def closing_db():
    db = _connect()
    try:
        with db:
            yield db
    finally:
        db.close()


@contextmanager
def run_scope(label: str | None = None, *, rag_enabled: bool | None = None):
    """Délimite un lancement du pipeline : tout appel LLM et chaque agent y sont rattachés."""
    run_id = start_run(label or str(_setting("RUN_LABEL", "run")), rag_enabled=rag_enabled)
    token = _run_id.set(run_id)
    try:
        yield run_id
        end_run(run_id, "ok")
    except BaseException:
        end_run(run_id, "error")
        raise
    finally:
        _run_id.reset(token)


def current_run() -> str | None:
    """Run courant ; hors pipeline (ex. `python -m agents.analyst`), un run « adhoc » est créé une fois."""
    if _run_id.get():
        return _run_id.get()
    if not enabled():
        return None
    key = str(db_path())
    if key not in _adhoc:
        _adhoc[key] = start_run("adhoc") or ""
    return _adhoc[key] or None


# --------------------------------------------------------------------------- #
# Agents et appels LLM
# --------------------------------------------------------------------------- #
def current_agent() -> str:
    return _agent.get()


@contextmanager
def attempt_scope(attempt: int):
    """Numéro de tentative d'un appel (0 = premier ; > 0 = relance après un JSON invalide)."""
    token = _attempt.set(attempt)
    try:
        yield
    finally:
        _attempt.reset(token)


@_safe
def _write_agent_run(agent: str, duration_ms: int, success: bool, items: int | None, error: str | None) -> None:
    run_id = current_run()
    if run_id:
        with closing_db() as db:
            db.execute("INSERT INTO agent_runs (run_id, ts, agent, duration_ms, success, items, error) "
                       "VALUES (?,?,?,?,?,?,?)", (run_id, time.time(), agent, duration_ms, int(success), items, error))


@contextmanager
def agent_scope(name: str):
    """Attribue à `name` les appels LLM faits dans le bloc, et mesure sa durée."""
    token, start, state = _agent.set(name), time.perf_counter(), {"items": None, "error": None}
    try:
        yield state
    except BaseException as exc:
        state["error"] = f"{type(exc).__name__}: {exc}"[:200]
        raise
    finally:
        _agent.reset(token)
        _write_agent_run(name, int((time.perf_counter() - start) * 1000), state["error"] is None,
                         state["items"], state["error"])


@_safe
def record_llm_call(*, input_tokens: int | None, output_tokens: int | None, input_chars: int, output_chars: int,
                    duration_ms: int, success: bool, error: str | None = None) -> None:
    run_id = current_run()
    if not run_id:
        return
    estimated = input_tokens is None or output_tokens is None
    tokens_in = input_tokens if input_tokens is not None else max(1, input_chars // 4)
    tokens_out = output_tokens if output_tokens is not None else (max(1, output_chars // 4) if success else 0)
    cost = (tokens_in * float(_setting("LLM_PRICE_IN_PER_MTOK", 0)) +
            tokens_out * float(_setting("LLM_PRICE_OUT_PER_MTOK", 0))) / 1_000_000
    with closing_db() as db:
        db.execute("INSERT INTO llm_calls (run_id, ts, agent, provider, model, input_tokens, output_tokens, estimated,"
                   " duration_ms, success, attempt, error, est_cost) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (run_id, time.time(), current_agent(), getattr(config, "LLM_PROVIDER", None),
                    getattr(config, "LLM_MODEL", None), tokens_in, tokens_out, int(estimated), duration_ms,
                    int(success), _attempt.get(), (error or None) and error[:200], cost))


def instrument(agents):
    """Enveloppe chaque agent d'un `AgentSet` : durée, succès, nombre d'éléments produits, et
    attribution des appels LLM. Retourne un nouvel ensemble ; l'original n'est pas modifié."""
    def wrap(name, function):
        def wrapper(*args, **kwargs):
            with agent_scope(name) as state:
                result = function(*args, **kwargs)
                state["items"] = len(result) if isinstance(result, (list, tuple)) else None
                return result
        wrapper.__name__ = getattr(function, "__name__", name)
        return wrapper

    changes = {field: wrap(AGENT_NAMES[field], getattr(agents, field)) for field in AGENT_NAMES}
    return dataclasses.replace(agents, **changes)