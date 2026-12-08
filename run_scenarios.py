"""Lance le pipeline sur des scénarios choisis (l'Agent 2 est remplacé par un fichier JSON).

    python run_scenarios.py scenarios/pim_validation.json --label validation
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import config
from orchestrator.graph import run_pipeline
from orchestrator.run import default_agents
from schemas import AnalysisResult, TestRequest


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Pipeline sur des scénarios imposés")
    p.add_argument("file", type=Path)
    p.add_argument("--label", default="scenarios")
    p.add_argument("--stability-runs", type=int, default=1)
    args = p.parse_args()

    analysis = AnalysisResult.model_validate_json(args.file.read_text(encoding="utf-8"))
    agents = default_agents(args.label)
    agents.analyze = lambda exploration, request: analysis      # scénarios imposés, pas de LLM pour l'analyse

    state = run_pipeline(
        agents,
        TestRequest(base_url=config.ORANGEHRM_URL, use_rag=False, stability_runs=args.stability_runs),
        label=args.label,
    )
    config.ensure_dirs()
    (config.ARTIFACTS_DIR / "run_state.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")
    print("\nParcours :", " → ".join(state.trace))
    saved = config.ARTIFACTS_DIR / "evaluation_report.json"
    if state.metrics and saved.exists():
        from evaluator.evaluator import format_report
        from evaluator.metrics import EvaluationReport
        print("\n" + format_report(EvaluationReport.model_validate_json(saved.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()