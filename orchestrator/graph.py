"""Orchestrateur LangGraph : le chef d'orchestre du pipeline.

Il ne fait le travail d'aucun agent. Il :
- transmet à chaque agent la sortie du précédent (état partagé) ;
- choisit l'étape suivante selon des règles déterministes, sans LLM ;
- borne les reprises (régénération d'un script refusé, réparation d'un test échoué).

    explorer → analyser → générer → valider ─┬→ générer   (script refusé, reprises restantes)
                                             ├→ exécuter  (scripts valides non exécutés)
                                             ├→ réparer   (réparation invalide, reprises restantes)
                                             └→ évaluer
                                  exécuter ──┬→ réparer   (échec, reprises restantes)
                                             └→ évaluer
                                  réparer → valider

Contrat à respecter par les agents : une vérification `Vn` donne un test `Tn`
(`test_id_for`). Un script réparé garde son `test_id` et incrémente `attempt`.

L'Agent 6 (`repair`) est optionnel : sans lui, aucune réparation n'est tentée et un test
échoué reste échoué jusqu'à l'évaluation.

Les agents sont injectés (`AgentSet`) : les tests utilisent de faux agents, la
production branche les vrais (`orchestrator.run.default_agents`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Optional

from langgraph.graph import END, START, StateGraph
from pydantic import Field

import config
from schemas import (
    AnalysisResult,
    ExplorationResult,
    GeneratedTest,
    Metrics,
    PipelineState,
    TestRequest,
    TestResult,
    TestStatus,
    ValidationReport,
    Verification,
)

log = logging.getLogger(__name__)


class GraphState(PipelineState):
    """État partagé : `PipelineState` (contrat commun) + compteurs propres à l'orchestrateur."""

    regen_attempts: dict[str, int] = Field(default_factory=dict)  # test_id -> régénérations
    trace: list[str] = Field(default_factory=list)                # nœuds traversés, dans l'ordre


@dataclass
class AgentSet:
    explore: Callable[[TestRequest], ExplorationResult]
    analyze: Callable[[ExplorationResult, TestRequest], AnalysisResult]
    generate: Callable[[AnalysisResult, TestRequest, list[Verification]], list[GeneratedTest]]
    validate: Callable[[list[GeneratedTest]], list[ValidationReport]]
    execute: Callable[[list[GeneratedTest]], list[TestResult]]
    evaluate: Callable[[GraphState], Metrics]
    # Agent 6 : optionnel. Sans lui, aucune réparation n'est tentée.
    repair: Optional[Callable[[list[TestResult], dict[str, GeneratedTest]], list[GeneratedTest]]] = None


# --------------------------------------------------------------------------- #
# Fonctions d'état pures (testables sans LangGraph)
# --------------------------------------------------------------------------- #
def test_id_for(verification: Verification) -> str:
    return "T" + verification.id.lstrip("Vv")


def _tests(state: GraphState) -> dict[str, GeneratedTest]:
    return {t.test_id: t for t in state.generated}


def _validation(state: GraphState, test_id: str) -> ValidationReport | None:
    return next((v for v in state.validations if v.test_id == test_id), None)


def _last_result(state: GraphState, test_id: str) -> TestResult | None:
    return next((r for r in reversed(state.results) if r.test_id == test_id), None)


def _merge(old: list, new: list, key: str = "test_id") -> list:
    """Remplace par clé les éléments existants, ajoute les nouveaux (ordre conservé)."""
    incoming = {getattr(n, key): n for n in new}
    merged = [incoming.pop(getattr(o, key), o) for o in old]
    return merged + list(incoming.values())


def to_regenerate(state: GraphState, max_regen: int) -> list[Verification]:
    """Vérifications à (re)générer : jamais générées, ou script d'origine refusé."""
    if state.analysis is None:
        return []
    tests, todo = _tests(state), []
    for v in state.analysis.verifications:
        test = tests.get(test_id_for(v))
        if test is None:
            todo.append(v)
            continue
        report = _validation(state, test.test_id)
        if (report and not report.valid and test.attempt == 0
                and state.regen_attempts.get(test.test_id, 0) < max_regen):
            todo.append(v)
    return todo


def to_execute(state: GraphState) -> list[GeneratedTest]:
    """Scripts valides dont la version courante n'a pas encore été exécutée."""
    out = []
    for t in state.generated:
        report = _validation(state, t.test_id)
        last = _last_result(state, t.test_id)
        already_run = last is not None and last.attempt == t.attempt
        if report and report.valid and not already_run:
            out.append(t)
    return out


def to_repair(state: GraphState, max_repair: int) -> list[str]:
    """Tests à confier à l'Agent 6 : échec à l'exécution, ou réparation refusée par l'Agent 4."""
    ids = []
    for t in state.generated:
        if state.repair_attempts.get(t.test_id, 0) >= max_repair:
            continue
        last, report = _last_result(state, t.test_id), _validation(state, t.test_id)
        failed_run = last is not None and last.attempt == t.attempt and last.status != TestStatus.PASSED
        rejected_repair = t.attempt > 0 and report is not None and not report.valid
        if failed_run or rejected_repair:
            ids.append(t.test_id)
    return ids


def route_after_validate(state: GraphState, max_regen: int, max_repair: int) -> str:
    if to_regenerate(state, max_regen) and state.generated:
        return "generate"
    if to_execute(state):
        return "execute"
    if to_repair(state, max_repair):
        return "repair"
    return "evaluate"


def route_after_execute(state: GraphState, max_repair: int) -> str:
    return "repair" if to_repair(state, max_repair) else "evaluate"


# --------------------------------------------------------------------------- #
# Construction du graphe
# --------------------------------------------------------------------------- #
def build_graph(agents: AgentSet, *, max_repair: int | None = None, max_regen: int | None = None):
    max_repair = config.MAX_REPAIR_ATTEMPTS if max_repair is None else max_repair
    max_regen = config.MAX_REPAIR_ATTEMPTS if max_regen is None else max_regen
    if agents.repair is None:
        max_repair = 0      # pas d'Agent 6 : aucune réparation, le flux va directement à l'évaluation

    def step(state: GraphState, name: str, **updates) -> dict:
        log.info("→ %s", name)
        return {"trace": state.trace + [name], **updates}

    def explore(state: GraphState) -> dict:
        return step(state, "explore", exploration=agents.explore(state.request))

    def analyze(state: GraphState) -> dict:
        return step(state, "analyze", analysis=agents.analyze(state.exploration, state.request))

    def generate(state: GraphState) -> dict:
        todo = to_regenerate(state, max_regen)
        regen = dict(state.regen_attempts)
        existing = _tests(state)
        for v in todo:
            if test_id_for(v) in existing:
                regen[test_id_for(v)] = regen.get(test_id_for(v), 0) + 1
        new = agents.generate(state.analysis, state.request, todo)
        new_ids = {t.test_id for t in new}
        return step(state, "generate",
                    generated=_merge(state.generated, new), regen_attempts=regen,
                    validations=[v for v in state.validations if v.test_id not in new_ids])

    def validate(state: GraphState) -> dict:
        pending = [t for t in state.generated if _validation(state, t.test_id) is None]
        reports = agents.validate(pending) if pending else []
        return step(state, "validate", validations=_merge(state.validations, reports))

    def execute(state: GraphState) -> dict:
        results = agents.execute(to_execute(state))
        return step(state, "execute", results=state.results + results)

    def repair(state: GraphState) -> dict:
        if agents.repair is None:       # garde-fou : normalement jamais atteint (max_repair = 0)
            return step(state, "repair")
        ids = to_repair(state, max_repair)
        tests = _tests(state)
        failures = [_last_result(state, i) for i in ids]
        repaired = agents.repair(failures, {i: tests[i] for i in ids})
        attempts = dict(state.repair_attempts)
        for t in repaired:
            attempts[t.test_id] = attempts.get(t.test_id, 0) + 1
        repaired_ids = {t.test_id for t in repaired}
        return step(state, "repair",
                    generated=_merge(state.generated, repaired), repair_attempts=attempts,
                    validations=[v for v in state.validations if v.test_id not in repaired_ids])

    def evaluate(state: GraphState) -> dict:
        return step(state, "evaluate", metrics=agents.evaluate(state))

    graph = StateGraph(GraphState)
    for name, fn in [("explore", explore), ("analyze", analyze), ("generate", generate),
                     ("validate", validate), ("execute", execute), ("repair", repair),
                     ("evaluate", evaluate)]:
        graph.add_node(name, fn)

    graph.add_edge(START, "explore")
    graph.add_edge("explore", "analyze")
    graph.add_edge("analyze", "generate")
    graph.add_edge("generate", "validate")
    graph.add_conditional_edges(
        "validate", lambda s: route_after_validate(s, max_regen, max_repair),
        {"generate": "generate", "execute": "execute", "repair": "repair", "evaluate": "evaluate"})
    graph.add_conditional_edges(
        "execute", lambda s: route_after_execute(s, max_repair),
        {"repair": "repair", "evaluate": "evaluate"})
    graph.add_edge("repair", "validate")
    graph.add_edge("evaluate", END)
    return graph.compile()


def run_pipeline(agents: AgentSet, request: TestRequest, **limits) -> GraphState:
    """Exécute le pipeline complet et retourne l'état final."""
    limits.pop("label", None)   # le label sert à l'évaluateur, pas à la construction du graphe
    result = build_graph(agents, **limits).invoke(
        GraphState(request=request), config={"recursion_limit": 100})
    return GraphState.model_validate(result)