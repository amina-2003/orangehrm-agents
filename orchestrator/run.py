"""Lance le pipeline.

    python -m orchestrator.run --fake                       # agents factices : teste le graphe
    python -m orchestrator.run --fake --fail T2             # T2 échoue puis est réparé
    python -m orchestrator.run --fake --never-fixable T3    # T3 atteint la limite de reprises
    python -m orchestrator.run --label avec-rag             # vrais agents, métriques dans artifacts/
    python -m orchestrator.run --no-rag --label sans-rag
"""

from __future__ import annotations

import argparse
import logging

import config
from orchestrator.graph import AgentSet, run_pipeline
from schemas import TestRequest


def default_agents(label: str = "run", use_rag: bool = True) -> AgentSet:
    """Les vrais agents, y compris l'évaluateur. `use_rag=False` désactive aussi la mémoire des réparations."""
    from agents.analyst import analyze
    from agents.executor import Executor
    from evaluator.evaluator import Evaluator
    from agents.explorer import run_exploration
    from agents.generator import Generator
    from agents.repairer import Repairer
    from agents.validator import Validator

    validator = Validator()
    # L'Agent 3 reçoit les erreurs de l'Agent 4 quand il doit régénérer un script refusé
    generator = Generator(feedback=lambda test_id: validator.errors.get(test_id, []))
    repairer = Repairer(use_rag=use_rag and config.RAG_ENABLED)
    executor = Executor()
    return AgentSet(
        explore=lambda request: run_exploration(),        # écrit aussi artifacts/pim_snapshot.json
        analyze=analyze,
        generate=generator.generate,
        validate=validator.validate,
        execute=executor.execute,
        repair=repairer.repair,
        evaluate=Evaluator(label=label, execute=executor.execute).evaluate,
        after_execute=repairer.after_execute,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Orchestrateur LangGraph")
    p.add_argument("--fake", action="store_true", help="utiliser de faux agents")
    p.add_argument("--fail", nargs="*", default=[], help="tests qui échouent puis sont réparés")
    p.add_argument("--never-fixable", nargs="*", default=[], help="tests jamais réparables")
    p.add_argument("--invalid", nargs="*", default=[], help="tests refusés à la 1re génération")
    p.add_argument("--no-rag", action="store_true")
    p.add_argument("--stability-runs", type=int, default=3,
                   help="nombre d'exécutions par test pour la stabilité (1 = pas de ré-exécution)")
    p.add_argument("--label", default=None, help="étiquette du lancement dans Grafana (ex. avec-rag, sans-rag)")
    args = p.parse_args()

    label = args.label or ("sans-rag" if args.no_rag else "avec-rag")
    if args.fake:
        from evaluator.evaluator import Evaluator
        from orchestrator.fakes import make_fake_agents
        agents = make_fake_agents(invalid_first=args.invalid, fail_first=args.fail,
                                  never_fixable=args.never_fixable)
        agents.evaluate = Evaluator(label=label, execute=agents.execute).evaluate   # vrai évaluateur, faux agents
    else:
        agents = default_agents(label, use_rag=not args.no_rag)

    state = run_pipeline(agents, TestRequest(base_url=config.ORANGEHRM_URL, use_rag=not args.no_rag,
                                             stability_runs=args.stability_runs), label=label)
    config.ensure_dirs()
    (config.ARTIFACTS_DIR / "run_state.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")
    print("\nParcours :", " → ".join(state.trace))
    saved = config.ARTIFACTS_DIR / "evaluation_report.json"
    if state.metrics and saved.exists():           # rapport écrit par l'évaluateur, stabilité comprise
        from evaluator.evaluator import format_report
        from evaluator.metrics import EvaluationReport
        print("\n" + format_report(EvaluationReport.model_validate_json(saved.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
