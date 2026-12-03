"""Faux agents pour tester le graphe et démontrer les boucles, sans navigateur ni LLM.

    invalid_first : tests dont le script est refusé à la première génération
    fail_first    : tests qui échouent à l'exécution, puis réussissent une fois réparés
    never_fixable : tests qui échouent toujours (la limite de reprises doit les arrêter)
"""

from __future__ import annotations

import schemas
from orchestrator.graph import AgentSet, GraphState, test_id_for


def make_fake_agents(*, invalid_first=(), fail_first=(), never_fixable=(),
                     always_invalid=()) -> AgentSet:
    generations: dict[str, int] = {}

    def explore(request):
        return schemas.ExplorationResult(pages=[schemas.PageSnapshot(url="u", title="t")])

    def analyze(exploration, request):
        features = [schemas.Feature(id=f"F{i}", name=n) for i, n in enumerate(request.scope, 1)]
        verifs = [schemas.Verification(id=f"V{i}", feature_id=f.id, title=f.name, steps=["s"],
                                       expected="e") for i, f in enumerate(features, 1)]
        return schemas.AnalysisResult(features=features, verifications=verifs)

    def generate(analysis, request, todo):
        out = []
        for v in todo:
            tid = test_id_for(v)
            generations[tid] = generations.get(tid, 0) + 1
            out.append(schemas.GeneratedTest(test_id=tid, verification_id=v.id,
                                             feature_id=v.feature_id, file_path=f"generated_tests/{tid}.spec.ts"))
        return out

    def validate(tests):
        reports = []
        for t in tests:
            bad = t.test_id in always_invalid or (t.test_id in invalid_first and generations[t.test_id] == 1
                                                  and t.attempt == 0)
            reports.append(schemas.ValidationReport(test_id=t.test_id, file_path=t.file_path,
                                                    valid=not bad, errors=["syntaxe"] if bad else []))
        return reports

    def execute(tests):
        results = []
        for t in tests:
            fails = t.test_id in never_fixable or (t.test_id in fail_first and t.attempt == 0)
            results.append(schemas.TestResult(
                test_id=t.test_id, file_path=t.file_path, attempt=t.attempt,
                status=schemas.TestStatus.FAILED if fails else schemas.TestStatus.PASSED,
                error_message="locator not found" if fails else None))
        return results

    def repair(failures, tests):
        return [tests[f.test_id].model_copy(update={"attempt": tests[f.test_id].attempt + 1})
                for f in failures]

    def evaluate(state: GraphState):
        valid = sum(1 for v in state.validations if v.valid)
        latest = {r.test_id: r for r in state.results}
        passed = sum(1 for r in latest.values() if r.status == schemas.TestStatus.PASSED)
        repaired = [t for t, n in state.repair_attempts.items() if n]
        fixed = sum(1 for t in repaired if latest.get(t) and latest[t].status == schemas.TestStatus.PASSED)
        covered = {t.feature_id for t in state.generated
                   if any(v.test_id == t.test_id and v.valid for v in state.validations)}
        M = schemas.MetricValue.of
        return schemas.Metrics(
            valid_rate=M(valid, len(state.generated)), success_rate=M(passed, len(latest)),
            repair_rate=M(fixed, len(repaired)), stability=None,
            coverage=M(len(covered), len(state.analysis.features)), rag_enabled=state.request.use_rag)

    return AgentSet(explore, analyze, generate, validate, execute, repair, evaluate)
