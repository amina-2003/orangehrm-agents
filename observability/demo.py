"""Jeu de données SYNTHÉTIQUE pour prévisualiser le tableau de bord Grafana.

    python -m observability.demo            # ajoute 14 lancements factices (étiquette « demo »)
    python -m observability.demo --clean    # les supprime

Ces données sont inventées : l'étiquette `demo` permet de les écarter dans Grafana
(variable « Étiquette ») et de ne jamais les confondre avec de vraies mesures.
"""

from __future__ import annotations

import argparse
import random
import time

from observability.metrics import AGENT_NAMES, closing_db, db_path

LABEL = "demo"


def populate(runs: int = 14, seed: int = 7) -> int:
    rng = random.Random(seed)
    now = time.time()
    with closing_db() as db:
        for i in range(runs):
            rag = i % 2 == 0
            start = now - (runs - i) * 5400 + rng.uniform(0, 600)
            run_id = f"demo{i:03d}"
            db.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",
                       (run_id, LABEL, start, start + 240, int(rag), "ollama", "llama3.1:8b", "ok"))
            t = start
            for agent, calls in (("analyst", 1), ("generator", 4), ("repairer", rng.randint(0, 3))):
                for _ in range(calls):
                    t += rng.uniform(5, 40)
                    tokens_in = rng.randint(1800, 2600) + (700 if rag else 0)      # le contexte RAG allonge le prompt
                    ok = rng.random() > 0.08
                    db.execute("INSERT INTO llm_calls (run_id, ts, agent, provider, model, input_tokens, output_tokens,"
                               " estimated, duration_ms, success, attempt, error, est_cost) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)",
                               (run_id, t, agent, "ollama", "llama3.1:8b", tokens_in,
                                rng.randint(200, 900) if ok else 0, 0, int(rng.uniform(4000, 30000)), int(ok),
                                0 if ok else 1, None if ok else "LLMError: JSON invalide"))
            for field, agent in AGENT_NAMES.items():
                db.execute("INSERT INTO agent_runs (run_id, ts, agent, duration_ms, success, items, error) "
                           "VALUES (?,?,?,?,?,?,NULL)", (run_id, start + 1, agent, int(rng.uniform(300, 45000)), 1, rng.randint(1, 4)))
    return runs


def clean() -> None:
    with closing_db() as db:
        for table in ("llm_calls", "agent_runs"):
            db.execute(f"DELETE FROM {table} WHERE run_id IN (SELECT run_id FROM runs WHERE label = ?)", (LABEL,))
        db.execute("DELETE FROM runs WHERE label = ?", (LABEL,))


def main() -> None:
    parser = argparse.ArgumentParser(description="Données de démonstration (synthétiques)")
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()
    if args.clean:
        clean()
        print(f"Données « {LABEL} » supprimées de {db_path()}")
    else:
        print(f"{populate()} lancements SYNTHÉTIQUES ajoutés dans {db_path()} (étiquette « {LABEL} »)")


if __name__ == "__main__":
    main()