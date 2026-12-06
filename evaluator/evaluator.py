"""Évaluateur : dernier maillon du pipeline (`AgentSet.evaluate`).

Il calcule les cinq métriques (`evaluator/metrics.py`), mesure la stabilité par ré-exécutions
et enregistre le résultat :

    artifacts/metrics.json            les cinq métriques du dernier lancement
    artifacts/evaluation_report.json  métriques + détail par test
    artifacts/runs/<label>_<date>.json  une copie par lancement, pour `evaluator.compare`

Aucun LLM. Les ré-exécutions de stabilité passent par l'Agent 5 (`execute`) : ce sont de vraies exécutions.

Usage (recalculer depuis un état sauvegardé, sans relancer le pipeline) :
    python -m evaluator.evaluator --state artifacts/run_state.json --stability-runs 1
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

import config
from evaluator.metrics import EvaluationReport, compute, measure_stability
from schemas import GeneratedTest, Metrics, TestResult, save_json

log = logging.getLogger(__name__)


class Evaluator:
    def __init__(self, *, label: str = "run", execute: Callable[[list[GeneratedTest]], list[TestResult]] | None = None,
                 stability_runs: int | None = None, generated_dir: Path | None = None, out_dir: Path | None = None):
        self.label = label
        self.execute = execute
        self.stability_runs = stability_runs          # None : valeur de la requête (TestRequest.stability_runs)
        self.generated_dir = generated_dir
        self.out_dir = Path(out_dir or config.ARTIFACTS_DIR)
        self.last_report: EvaluationReport | None = None

    def evaluate(self, state) -> Metrics:
        """Interface de l'orchestrateur : état final -> `Metrics`."""
        runs = self.stability_runs if self.stability_runs is not None else state.request.stability_runs
        stability, note = None, None
        if runs > 1 and self.execute:
            try:
                stability = measure_stability(state, self.execute, runs)
            except Exception as exc:                  # la mesure de stabilité ne doit pas faire perdre les autres métriques
                note = f"stabilité non mesurée : {type(exc).__name__}: {exc}"[:200]
                log.warning(note)
        report = compute(state, label=self.label, generated_dir=self.generated_dir, stability=stability)
        if note:
            report.notes.append(note)
        self.last_report = report
        self._save(report)
        return report.metrics

    def _save(self, report: EvaluationReport) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "runs").mkdir(exist_ok=True)
        save_json(report.metrics, self.out_dir / "metrics.json")
        save_json(report, self.out_dir / "evaluation_report.json")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        save_json(report, self.out_dir / "runs" / f"{report.label}_{stamp}.json")


def format_report(report: EvaluationReport) -> str:
    m = report.metrics
    pct = lambda v: "n/a" if v.value is None else f"{v.value:.0%}"
    line = lambda name, v: f"{name:<22}{pct(v):>5}   ({v.numerator}/{v.denominator})"
    out = [f"MÉTRIQUES — {report.label} (RAG {'activé' if m.rag_enabled else 'désactivé'})",
           line("Scripts valides", m.valid_rate), line("Réussite (1re exéc.)", m.success_rate),
           line("Réparation validée", m.repair_rate),
           f"{'Stabilité':<22}{'n/a' if m.stability is None else format(m.stability, '.0%'):>5}",
           line("Couverture", m.coverage), "",
           line("Réussite finale", report.final_success), line("Couverture (réussie)", report.coverage_passing)]
    out += ["", "TEST   VALIDE  1re       FINALE    RÉPAR.  RÉGÉN.  STABLE"]
    for t in report.per_test:
        out.append(f"{t['test_id']:<6} {str(t['valid']):<7}{str(t['initial']):<9}{str(t['final']):<10}"
                   f"{t['repairs']:<8}{t['regenerations']:<8}{'-' if t['stable'] is None else t['stable']}")
    out += [f"\nNote : {n}" for n in report.notes]
    return "\n".join(out)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Recalculer les métriques depuis un état sauvegardé")
    p.add_argument("--state", type=Path, default=config.ARTIFACTS_DIR / "run_state.json")
    p.add_argument("--stability-runs", type=int, default=1, help="1 = ne pas ré-exécuter (défaut)")
    p.add_argument("--label", default="recalcul")
    args = p.parse_args()

    from agents.executor import Executor
    from orchestrator.graph import GraphState

    state = GraphState.model_validate_json(args.state.read_text(encoding="utf-8"))
    evaluator = Evaluator(label=args.label, execute=Executor().execute if args.stability_runs > 1 else None,
                          stability_runs=args.stability_runs)
    evaluator.evaluate(state)
    print(format_report(evaluator.last_report))


if __name__ == "__main__":
    main()
