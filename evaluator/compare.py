"""Agrège plusieurs lancements : moyenne ± écart-type par métrique et par configuration.

C'est le tableau de comparaison (avec / sans RAG) de la présentation. Chaque lancement de
`python -m orchestrator.run --label <étiquette>` ajoute un fichier dans `artifacts/runs/`.

Usage :
    python -m evaluator.compare                       # groupes par étiquette
    python -m evaluator.compare --by rag              # avec RAG / sans RAG, quelle que soit l'étiquette
    python -m evaluator.compare --md artifacts/comparaison.md
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import config

METRICS = [("valid_rate", "Scripts valides"), ("success_rate", "Réussite (1re exécution)"),
           ("repair_rate", "Réparation validée"), ("stability", "Stabilité"), ("coverage", "Couverture")]


def load_runs(directory: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(directory).glob("*.json"))]


def _value(report: dict, name: str) -> float | None:
    raw = report["metrics"][name]
    return raw if not isinstance(raw, dict) else raw["value"]


def group_key(report: dict, by: str) -> str:
    if by == "rag":
        return "avec RAG" if report["metrics"]["rag_enabled"] else "sans RAG"
    return report["label"]


def aggregate(reports: list[dict], by: str = "label") -> dict[str, dict]:
    """{groupe: {"n": lancements, métrique: (moyenne, écart-type, nb de valeurs)}}.
    Une valeur None (dénominateur nul, stabilité non mesurée) est écartée, pas comptée comme 0."""
    groups: dict[str, list[dict]] = {}
    for r in reports:
        groups.setdefault(group_key(r, by), []).append(r)
    result = {}
    for name, rs in sorted(groups.items()):
        row = {"n": len(rs)}
        for metric, _ in METRICS:
            values = [v for v in (_value(r, metric) for r in rs) if v is not None]
            row[metric] = (statistics.fmean(values), statistics.stdev(values) if len(values) > 1 else 0.0,
                           len(values)) if values else None
        result[name] = row
    return result


def format_table(aggregated: dict[str, dict], markdown: bool = False) -> str:
    groups = list(aggregated)
    cell = lambda v: "n/a" if v is None else (f"{v[0]:.0%}" if v[2] == 1 else f"{v[0]:.0%} ± {v[1] * 100:.0f}")
    header = ["Métrique"] + [f"{g} (n={aggregated[g]['n']})" for g in groups]
    rows = [[label] + [cell(aggregated[g][metric]) for g in groups] for metric, label in METRICS]
    if markdown:
        lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows])
    widths = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    fmt = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths))
    return "\n".join([fmt(header), "  ".join("-" * w for w in widths)] + [fmt(r) for r in rows])


def main() -> None:
    p = argparse.ArgumentParser(description="Comparer des lancements (moyenne ± écart-type)")
    p.add_argument("--dir", type=Path, default=config.ARTIFACTS_DIR / "runs")
    p.add_argument("--by", choices=["label", "rag"], default="label")
    p.add_argument("--md", type=Path, help="écrire le tableau au format Markdown")
    args = p.parse_args()

    reports = load_runs(args.dir) if args.dir.exists() else []
    if not reports:
        raise SystemExit(f"Aucun lancement dans {args.dir} : lancez `python -m orchestrator.run --label ...` d'abord.")
    aggregated = aggregate(reports, args.by)
    print(format_table(aggregated))
    print("\nLecture : moyenne ± écart-type (en points de pourcentage) sur les lancements d'un groupe.")
    if any(v["n"] < 3 for v in aggregated.values()):
        print("Attention : moins de 3 lancements dans un groupe, l'écart-type n'est pas fiable.")
    if args.md:
        args.md.write_text(format_table(aggregated, markdown=True) + "\n", encoding="utf-8")
        print(f"Tableau Markdown : {args.md}")


if __name__ == "__main__":
    main()
