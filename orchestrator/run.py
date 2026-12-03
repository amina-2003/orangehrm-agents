"""Lance le pipeline.

    python -m orchestrator.run --fake                       # agents factices : teste le graphe
    python -m orchestrator.run --fake --fail T2             # T2 échoue puis est réparé
    python -m orchestrator.run --fake --never-fixable T3    # T3 atteint la limite de reprises
    python -m orchestrator.run                              # vrais agents (agents 1 et 2 branchés)
"""

from __future__ import annotations

import argparse
import logging

import config
from orchestrator.graph import AgentSet, run_pipeline
from schemas import TestRequest


def default_agents() -> AgentSet:
    """Vrais agents. Les agents pas encore développés lèvent une erreur explicite :
    remplacez chaque `_todo(...)` par la fonction réelle au fur et à mesure."""
    from agents.analyst import analyze
    from agents.explorer import PimExplorer

    def _todo(name):
        def missing(*args, **kwargs):
            raise NotImplementedError(f"{name} n'est pas encore branché dans orchestrator/run.py")
        return missing

    return AgentSet(
        explore=lambda request: PimExplorer().run(),
        analyze=analyze,
        generate=_todo("Agent 3 (génération)"),
        validate=_todo("Agent 4 (validation)"),
        execute=_todo("Agent 5 (exécution)"),
        repair=_todo("Agent 6 (réparation)"),
        evaluate=_todo("Évaluateur"),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Orchestrateur LangGraph")
    p.add_argument("--fake", action="store_true", help="utiliser de faux agents")
    p.add_argument("--fail", nargs="*", default=[], help="tests qui échouent puis sont réparés")
    p.add_argument("--never-fixable", nargs="*", default=[], help="tests jamais réparables")
    p.add_argument("--invalid", nargs="*", default=[], help="tests refusés à la 1re génération")
    p.add_argument("--no-rag", action="store_true")
    args = p.parse_args()

    if args.fake:
        from orchestrator.fakes import make_fake_agents
        agents = make_fake_agents(invalid_first=args.invalid, fail_first=args.fail,
                                  never_fixable=args.never_fixable)
    else:
        agents = default_agents()

    state = run_pipeline(agents, TestRequest(base_url=config.ORANGEHRM_URL, use_rag=not args.no_rag))
    print("\nParcours :", " → ".join(state.trace))
    print("Réparations :", state.repair_attempts or "aucune")
    if state.metrics:
        m = state.metrics
        print(f"Tests valides {m.valid_rate.numerator}/{m.valid_rate.denominator} · "
              f"réussite {m.success_rate.numerator}/{m.success_rate.denominator} · "
              f"réparation {m.repair_rate.numerator}/{m.repair_rate.denominator} · "
              f"couverture {m.coverage.numerator}/{m.coverage.denominator}")


if __name__ == "__main__":
    main()
