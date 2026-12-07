"""Agent 6 : Diagnostic et réparation (self-healing).

Rôle (document d'architecture) : analyser l'échec d'un test, comparer avec l'état
actuel de l'interface, interroger l'historique (RAG) puis proposer une correction
ciblée, qui repasse ensuite par l'Agent 4 (validation) et l'Agent 5 (exécution).

Garde-fous déterministes (le LLM ne juge pas sa propre réparation) :
- le LLM ne réécrit pas le script : il propose des remplacements « old -> new » ;
- chaque `old` doit exister tel quel dans le script (sinon : hallucination, rejeté) ;
- les assertions ne peuvent ni être supprimées, ni affaiblies, ni modifiées ;
- `test.skip`, `try/catch`, `waitForTimeout` sont interdits dans le code ajouté.

Si aucune correction valable n'est trouvée, le script est recopié inchangé avec
`attempt + 1` : le compteur de tentatives de l'orchestrateur progresse, la boucle
reste donc bornée.

Entrées/sorties : `repair(failures, tests)` correspond à `AgentSet.repair` de l'orchestrateur.
"""

from __future__ import annotations

import argparse
import difflib
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

import config
from agents.analyst import render_snapshot
from llm import LLMError, call_llm_json
from rag.history import RepairHistory, format_context
from schemas import (
    Diagnosis,
    ExplorationResult,
    FailureCategory,
    GeneratedTest,
    LocatorChange,
    RepairProposal,
    RepairRecord,
    TestResult,
    TestStatus,
    load_json,
)

log = logging.getLogger(__name__)

PROMPT_VERSION = "repairer-v1"
FORBIDDEN_IN_FIX = re.compile(r"waitForTimeout|test\.(?:skip|fixme)|\.skip\(|\.catch\(|\btry\s*\{")


class RepairError(RuntimeError):
    """Entrée inexploitable (script introuvable...)."""


# --------------------------------------------------------------------------- #
# Garde-fous déterministes (réutilisables par l'Agent 4)
# --------------------------------------------------------------------------- #
def _skip_string(code: str, i: int) -> int:
    """`i` pointe sur un guillemet ouvrant ; retourne l'indice après le guillemet fermant."""
    quote, i = code[i], i + 1
    while i < len(code) and code[i] != quote:
        i += 2 if code[i] == "\\" else 1
    return i + 1


def _balanced(code: str, i: int) -> int:
    """`i` pointe sur « ( » ; retourne l'indice de la « ) » correspondante (-1 si absente)."""
    depth = 0
    while i < len(code):
        c = code[i]
        if c in "'\"`":
            i = _skip_string(code, i)
            continue
        depth += c == "("
        depth -= c == ")"
        if depth == 0:
            return i
        i += 1
    return -1


def assertion_signature(code: str) -> list[tuple[str, str]]:
    """Liste des assertions d'un script : (matcher, arguments), ex. ('toHaveURL', '/viewPersonalDetails/').

    Le locator placé dans `expect(...)` est ignoré : le changer est une réparation légitime.
    Les valeurs attendues (arguments du matcher) comptent : les modifier affaiblirait le test.
    """
    found = []
    for m in re.finditer(r"\bexpect\s*(?:\.\w+)?\s*\(", code):
        close = _balanced(code, m.end() - 1)
        if close == -1:
            found.append(("<unparsed>", ""))
            continue
        tail = re.match(r"\s*\.\s*((?:not\s*\.\s*)?to\w+)\s*\(", code[close + 1:])
        if not tail:
            found.append(("<unparsed>", ""))
            continue
        args_open = close + 1 + tail.end() - 1
        args_close = _balanced(code, args_open)
        args = code[args_open + 1:args_close] if args_close != -1 else ""
        found.append((re.sub(r"\s+", "", tail.group(1)), re.sub(r"\s+", " ", args).strip()))
    return found


def assertions_preserved(before: str, after: str) -> bool:
    """Vrai si chaque assertion d'origine est toujours là, à l'identique (en ajouter est permis)."""
    return not (Counter(assertion_signature(before)) - Counter(assertion_signature(after)))


def apply_changes(script: str, changes: list[LocatorChange]) -> tuple[str, list[LocatorChange], list[str]]:
    """Applique les remplacements valides. Retourne (script, appliqués, motifs de rejet)."""
    applied, rejected = [], []
    for change in changes:
        if not change.old.strip() or change.old == change.new:
            rejected.append("remplacement vide ou sans effet")
        elif change.old not in script:
            rejected.append(f"texte absent du script : {change.old[:60]!r}")
        elif FORBIDDEN_IN_FIX.search(change.new):
            rejected.append(f"construction interdite : {change.new[:60]!r}")
        else:
            script = script.replace(change.old, change.new)
            applied.append(change)
    return script, applied, rejected


# --------------------------------------------------------------------------- #
# Prompts
# --------------------------------------------------------------------------- #
class _LLMRepair(BaseModel):
    category: FailureCategory
    analysis: str
    changes: list[LocatorChange] = Field(default_factory=list)


class RepairOutcome(BaseModel):
    """Trace complète d'une tentative (sauvegardée dans artifacts/repairs/)."""

    diagnosis: Diagnosis
    proposal: RepairProposal
    error_message: str
    applied: bool
    rejected: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = """You repair Playwright (TypeScript) end-to-end tests for the OrangeHRM web application
that fail after a user-interface change.

Rules:
- Diagnose the cause, then fix it with the smallest possible change.
- Express the fix ONLY as exact text replacements ("old" -> "new"). "old" must be copied verbatim from the script.
- You may change locators, fix waits using web-first assertions, and fix test data.
- NEVER remove, weaken or change an assertion (expect calls, their matchers and expected values).
  Never add test.skip, try/catch or waitForTimeout.
- Use only elements that exist in the current interface snapshot. Do not invent elements.
- If the failure is not caused by a locator or a timing problem (the application behavior changed,
  or there may be a real bug), return an empty "changes" list and explain.
- "category" is one of: locator_obsolete, timing, data, app_behavior_changed, other.
- Write "analysis" in French, in two sentences at most.
- Answer with a single JSON object and nothing else.
"""

USER_PROMPT = """## Failing test script
{script}

## Failure (attempt {attempt})
{error}

## Current interface snapshot
{snapshot}

## Similar past repairs (may be empty)
{history}

## Expected JSON format
{{
  "category": "locator_obsolete",
  "analysis": "cause en français",
  "changes": [{{"old": "text copied from the script", "new": "replacement"}}]
}}
"""


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #
class Repairer:
    def __init__(self, *, history: RepairHistory | None = None,
                 snapshot_provider: Callable[[], ExplorationResult] | None = None,
                 llm_json: Callable = call_llm_json, generated_dir: Path | None = None,
                 repairs_dir: Path | None = None, use_rag: bool | None = None):
        self.history = history
        self.snapshot_provider = snapshot_provider
        self.llm_json = llm_json
        self.generated_dir = Path(generated_dir or config.GENERATED_DIR)
        self.repairs_dir = Path(repairs_dir or config.ARTIFACTS_DIR / "repairs")
        self.use_rag = config.RAG_ENABLED if use_rag is None else use_rag
        self.outcomes: dict[tuple[str, int], RepairOutcome] = {}   # en attente du verdict d'exécution

    # -- API orchestrateur -------------------------------------------------- #
    def repair(self, failures: list[TestResult], tests: dict[str, GeneratedTest]) -> list[GeneratedTest]:
        """Une tentative de réparation par échec. Toujours un `GeneratedTest` par échec."""
        ui, ui_checked = self._current_ui() if failures else (None, False)
        return [self._repair_one(f, tests[f.test_id], ui, ui_checked) for f in failures]

    def after_execute(self, results: list[TestResult]) -> None:
        """Appelé après chaque exécution : écrit dans l'historique le verdict des réparations."""
        for r in results:
            outcome = self.outcomes.pop((r.test_id, r.attempt), None)
            if outcome is None:
                continue
            record = RepairRecord(
                test_id=r.test_id, failure_category=outcome.diagnosis.category,
                error_message=outcome.error_message, diagnosis=outcome.diagnosis.analysis,
                changes=outcome.proposal.changes,
                success=outcome.applied and r.status == TestStatus.PASSED)
            self._history().add(record)

    # -- étapes ------------------------------------------------------------- #
    def _history(self) -> RepairHistory:
        if self.history is None:
            self.history = RepairHistory()
        return self.history

    def _current_ui(self) -> tuple[ExplorationResult | None, bool]:
        try:
            if self.snapshot_provider is None:
                from agents.explorer import PimExplorer
                return PimExplorer().run(), True
            return self.snapshot_provider(), True
        except Exception as exc:  # la réparation continue, sans l'état actuel de l'interface
            log.warning("État actuel de l'interface indisponible (%s)", exc)
            return None, False

    def _similar(self, error: str) -> str:
        if not self.use_rag:
            return ""
        try:
            return format_context(self._history().similar(error, k=config.RAG_TOP_K))
        except Exception as exc:
            log.warning("Historique indisponible (%s)", exc)
            return ""

    def _resolve(self, path: str) -> Path:
        p = Path(path)
        return p if p.is_absolute() else config.ROOT_DIR / p

    def _repair_one(self, failure: TestResult, test: GeneratedTest, ui, ui_checked: bool) -> GeneratedTest:
        source = self._resolve(test.file_path)
        if not source.exists():
            raise RepairError(f"Script introuvable : {source}")
        script = source.read_text(encoding="utf-8")
        attempt = test.attempt + 1
        error = (failure.error_message or "(no message)")[:1500]
        history_text = self._similar(error)

        category, analysis, changes, rejected = FailureCategory.OTHER, "", [], []
        try:
            answer = self.llm_json(SYSTEM_PROMPT, USER_PROMPT.format(
                script=script, attempt=attempt, error=error,
                snapshot=render_snapshot(ui, 60) if ui else "(unavailable)",
                history=history_text or "(none)"), _LLMRepair)
            category, analysis, changes = answer.category, answer.analysis, answer.changes
        except LLMError as exc:
            analysis = f"LLM indisponible ou réponse invalide : {exc}"

        new_script, applied, rejected = apply_changes(script, changes)
        if applied and not assertions_preserved(script, new_script):
            rejected.append("assertions supprimées ou modifiées : réparation refusée")
            new_script, applied = script, []
        if rejected:
            analysis = f"{analysis} [rejeté : {'; '.join(rejected)}]".strip()

        target = self.generated_dir / f"{test.test_id}.r{attempt}.spec.ts"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new_script, encoding="utf-8")
        shown = str(target.relative_to(config.ROOT_DIR)) if target.is_relative_to(config.ROOT_DIR) else str(target)

        outcome = RepairOutcome(
            diagnosis=Diagnosis(test_id=test.test_id, category=category, analysis=analysis,
                                current_ui_checked=ui_checked),
            proposal=RepairProposal(test_id=test.test_id, attempt=attempt, original_file=test.file_path,
                                    repaired_file=shown, changes=applied, assertions_preserved=True,
                                    rag_used=bool(history_text)),
            error_message=error, applied=bool(applied), rejected=rejected)
        self.outcomes[(test.test_id, attempt)] = outcome
        self.repairs_dir.mkdir(parents=True, exist_ok=True)
        (self.repairs_dir / f"{test.test_id}.r{attempt}.json").write_text(
            outcome.model_dump_json(indent=2), encoding="utf-8")
        log.info("Réparation %s tentative %d : %s, %d correction(s) appliquée(s)",
                 test.test_id, attempt, category.value, len(applied))

        return test.model_copy(update={"file_path": shown, "attempt": attempt,
                                       "prompt_version": PROMPT_VERSION, "rag_used": bool(history_text)})


# --------------------------------------------------------------------------- #
# Ligne de commande : tester l'Agent 6 seul, sans le reste du pipeline
# --------------------------------------------------------------------------- #
def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Agent 6 : réparer un script en échec")
    p.add_argument("--script", type=Path, default=config.FIXTURES_DIR / "sample_failing_test.spec.ts")
    p.add_argument("--error", default=None, help="message d'erreur (défaut : celui de la fixture)")
    p.add_argument("--snapshot", type=Path, default=config.FIXTURES_DIR / "pim_snapshot.json")
    p.add_argument("--no-rag", action="store_true")
    args = p.parse_args()

    error = args.error or (config.FIXTURES_DIR / "sample_failing_error.txt").read_text(encoding="utf-8")
    config.ensure_dirs()
    agent = Repairer(snapshot_provider=lambda: load_json(ExplorationResult, args.snapshot),
                     use_rag=not args.no_rag)
    test = GeneratedTest(test_id="T_demo", verification_id="V_demo", feature_id="F_demo",
                         file_path=str(args.script))
    failure = TestResult(test_id="T_demo", file_path=str(args.script), status=TestStatus.FAILED,
                         error_message=error)
    repaired, = agent.repair([failure], {"T_demo": test})

    outcome = agent.outcomes[("T_demo", 1)]
    print(f"\nCause : {outcome.diagnosis.category.value}\n{outcome.diagnosis.analysis}\n")
    before = args.script.read_text(encoding="utf-8").splitlines()
    after = (config.ROOT_DIR / repaired.file_path if not Path(repaired.file_path).is_absolute()
             else Path(repaired.file_path)).read_text(encoding="utf-8").splitlines()
    diff = list(difflib.unified_diff(before, after, "avant", "après", lineterm=""))
    print("\n".join(diff) if diff else "Aucune modification appliquée.")
    print(f"\nScript réparé : {repaired.file_path}")


if __name__ == "__main__":
    main()