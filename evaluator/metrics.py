"""Les cinq métriques : calcul pur et déterministe, sans LLM.

Définitions (`MetricValue` donne toujours numérateur et dénominateur, jamais un pourcentage seul) :

- **valid_rate**   scripts valides / scripts générés. Chaque régénération demandée à l'Agent 3 est un
                   script de plus : un script refusé puis corrigé compte 1 valide sur 2 générés.
- **success_rate** tests réussis / tests exécutés, à la PREMIÈRE exécution (avant toute réparation).
                   C'est la qualité de la génération ; la réussite finale est dans `final_success`.
- **repair_rate**  tests réparés qui passent, sans assertion affaiblie / tests à réparer
                   (= tests qui ont échoué à la première exécution). L'absence d'affaiblissement est
                   revérifiée ici, indépendamment de l'Agent 4, en comparant les fichiers.
- **stability**    part des tests dont le résultat (réussi ou non) est identique sur N exécutions.
- **coverage**     fonctionnalités vérifiées par au moins un test valide / fonctionnalités retenues.
                   Le dénominateur vient de l'Agent 2 (déterministe), pas du LLM.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Callable

from pydantic import BaseModel, Field

import config
from agents.repairer import assertions_preserved
from schemas import GeneratedTest, Metrics, MetricValue, TestResult, TestStatus

if TYPE_CHECKING:  # évite un import circulaire avec l'orchestrateur
    from orchestrator.graph import GraphState

M = MetricValue.of
PASSED = TestStatus.PASSED


class EvaluationReport(BaseModel):
    """Les cinq métriques, plus ce qui permet de les interpréter."""

    label: str = "run"
    metrics: Metrics
    final_success: MetricValue                    # tests réussis APRÈS réparations / tests exécutés
    coverage_passing: MetricValue                 # fonctionnalités couvertes par un test qui passe
    regenerations: int = 0
    repair_attempts: dict[str, int] = Field(default_factory=dict)
    per_test: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else config.ROOT_DIR / p


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def measure_stability(state: "GraphState", execute: Callable[[list[GeneratedTest]], list[TestResult]],
                      runs: int) -> dict[str, list[bool]] | None:
    """Ré-exécute la version finale de chaque test déjà exécuté (runs - 1 fois).
    Retourne, par test, la liste des résultats (True = réussi), le premier venant du pipeline."""
    if runs <= 1:
        return None
    tests = {t.test_id: t for t in state.generated}
    latest = {}
    for r in state.results:
        latest[r.test_id] = r
    flags = {tid: [r.status == PASSED] for tid, r in latest.items() if tid in tests}
    to_run = [tests[tid] for tid in flags]
    for _ in range(runs - 1):
        for result in execute(to_run):
            flags[result.test_id].append(result.status == PASSED)
    return flags


def compute(state: "GraphState", *, label: str = "run", generated_dir: Path | None = None,
            stability: dict[str, list[bool]] | None = None) -> EvaluationReport:
    """Calcule les métriques à partir de l'état final du pipeline."""
    gdir = Path(generated_dir or config.GENERATED_DIR)
    notes: list[str] = []
    tests = {t.test_id: t for t in state.generated}
    valid = {v.test_id: v.valid for v in state.validations}

    by_test: dict[str, list[TestResult]] = {}
    for r in state.results:
        if r.run_index == 0:
            by_test.setdefault(r.test_id, []).append(r)
    initial = {tid: next((r for r in rs if r.attempt == 0), None) for tid, rs in by_test.items()}
    initial = {tid: r for tid, r in initial.items() if r}
    latest = {tid: rs[-1] for tid, rs in by_test.items()}

    # 1. scripts valides / scripts générés (régénérations incluses)
    generated_scripts = len(tests) + sum(state.regen_attempts.values())
    valid_scripts = sum(1 for tid, t in tests.items() if tid in initial or (t.attempt == 0 and valid.get(tid)))
    valid_rate = M(valid_scripts, generated_scripts)

    # 2. réussite à la première exécution (et réussite finale, pour information)
    success_rate = M(sum(r.status == PASSED for r in initial.values()), len(initial))
    final_success = M(sum(r.status == PASSED for r in latest.values()), len(latest))

    # 3. réparations réussies sans affaiblissement
    def assertions_kept(tid: str) -> bool:
        before, after = _read(gdir / f"{tid}.spec.ts"), _read(_resolve(tests[tid].file_path))
        if before is None or after is None:
            notes.append(f"{tid} : fichiers introuvables, absence d'affaiblissement déduite du rapport de l'Agent 4")
            return bool(valid.get(tid))
        return assertions_preserved(before, after)

    to_repair = [tid for tid, r in initial.items() if r.status != PASSED]
    fixed = [tid for tid in to_repair if tid in tests and latest[tid].attempt > 0 and latest[tid].status == PASSED
             and assertions_kept(tid)]
    repair_rate = M(len(fixed), len(to_repair))

    # 4. stabilité (si mesurée)
    stable = None
    if stability:
        stable = round(sum(1 for flags in stability.values() if len(set(flags)) == 1) / len(stability), 3)
    else:
        notes.append("stabilité non mesurée (une seule exécution par test)")

    # 5. couverture des fonctionnalités retenues
    features = state.analysis.features if state.analysis else []
    covered = {t.feature_id for tid, t in tests.items() if valid.get(tid)}
    passing = {t.feature_id for tid, t in tests.items() if tid in latest and latest[tid].status == PASSED}
    ids = {f.id for f in features}
    coverage = M(len(covered & ids), len(ids))
    coverage_passing = M(len(passing & ids), len(ids))

    per_test = [{
        "test_id": tid, "feature_id": t.feature_id, "valid": bool(valid.get(tid)),
        "initial": initial[tid].status.value if tid in initial else None,
        "final": latest[tid].status.value if tid in latest else None,
        "repairs": state.repair_attempts.get(tid, 0), "regenerations": state.regen_attempts.get(tid, 0),
        "stable": (len(set(stability[tid])) == 1) if stability and tid in stability else None,
    } for tid, t in sorted(tests.items())]

    return EvaluationReport(
        label=label, final_success=final_success, coverage_passing=coverage_passing,
        regenerations=sum(state.regen_attempts.values()), repair_attempts=dict(state.repair_attempts),
        per_test=per_test, notes=sorted(set(notes)),
        metrics=Metrics(valid_rate=valid_rate, success_rate=success_rate, repair_rate=repair_rate,
                        stability=stable, coverage=coverage, rag_enabled=state.request.use_rag))
