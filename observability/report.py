"""Consommation des agents en ligne de commande (mêmes mesures que Grafana).

    python -m observability.report
    python -m observability.report --label avec-rag
"""

from __future__ import annotations

import argparse
import sqlite3

from observability.metrics import db_path


def _table(headers: list[str], rows: list[tuple]) -> str:
    cells = [headers] + [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(headers))]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths))
    return "\n".join([line(cells[0]), "  ".join("-" * w for w in widths)] + [line(r) for r in cells[1:]])


def build_report(label: str | None = None) -> str:
    path = db_path()
    if not path.exists():
        return f"Aucune mesure ({path} n'existe pas encore : lancez le pipeline)."
    where, args = ("WHERE r.label = ?", (label,)) if label else ("", ())
    db = sqlite3.connect(path)
    try:
        agents = db.execute(
            "SELECT c.agent, COUNT(*), SUM(c.input_tokens), SUM(c.output_tokens), ROUND(AVG(c.duration_ms)/1000.0, 1), "
            "SUM(1 - c.success), SUM(c.attempt > 0) FROM llm_calls c JOIN runs r ON r.run_id = c.run_id "
            f"{where} GROUP BY c.agent ORDER BY SUM(c.input_tokens + c.output_tokens) DESC", args).fetchall()
        rag = db.execute(
            "SELECT CASE r.rag_enabled WHEN 1 THEN 'avec RAG' WHEN 0 THEN 'sans RAG' ELSE '?' END, COUNT(DISTINCT r.run_id), "
            "ROUND(1.0 * SUM(c.input_tokens + c.output_tokens) / COUNT(DISTINCT r.run_id)), "
            "ROUND(SUM(c.duration_ms) / 1000.0 / COUNT(DISTINCT r.run_id), 1) "
            f"FROM runs r JOIN llm_calls c ON c.run_id = r.run_id {where} GROUP BY r.rag_enabled", args).fetchall()
    finally:
        db.close()
    if not agents:
        return "Aucun appel LLM enregistré" + (f" pour l'étiquette « {label} »." if label else ".")
    return ("CONSOMMATION PAR AGENT\n" +
            _table(["agent", "appels", "tokens in", "tokens out", "durée moy (s)", "échecs", "relances"], agents) +
            "\n\nAVEC / SANS RAG\n" +
            _table(["configuration", "lancements", "tokens / lancement", "temps LLM / lancement (s)"], rag))


def main() -> None:
    parser = argparse.ArgumentParser(description="Consommation des agents")
    parser.add_argument("--label", default=None)
    print(build_report(parser.parse_args().label))


if __name__ == "__main__":
    main()