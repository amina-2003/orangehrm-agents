"""Agent 2 : Analyse.

Rôle (document d'architecture) : à partir du snapshot de l'Agent 1, identifier les
éléments pertinents et les vérifications observables possibles pour le périmètre
(fonctionnalités du module PIM). Cet agent utilise le LLM, enrichi par le RAG
(documentation OrangeHRM) lorsque `use_rag` est actif.

Entrée : `ExplorationResult` (artifacts/pim_snapshot.json) et `TestRequest`.
Sortie : `AnalysisResult` (artifacts/test_intents.json).

Principe de conception : le LLM ne propose QUE les vérifications. Tout ce qui doit
être déterministe est fait en Python : numérotation des fonctionnalités (base de la
couverture), rattachement des vérifications, filtrage des éléments inexistants.

Usage :
    python -m agents.analyst                 # lit artifacts/pim_snapshot.json
    python -m agents.analyst --no-rag        # sans RAG (comparaison avec/sans)
    python -m agents.analyst --fixture       # lit fixtures/pim_snapshot.json
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

import config
from llm import call_llm_json
from rag.retriever import Retriever, format_context
from schemas import (
    AnalysisResult,
    ExplorationResult,
    Feature,
    TestRequest,
    Verification,
    load_json,
    save_json,
)

log = logging.getLogger(__name__)

PROMPT_VERSION = "analyst-v1"
MAX_ELEMENTS_PER_PAGE_IN_PROMPT = 80


class AnalysisError(RuntimeError):
    """L'analyse n'a produit aucune vérification exploitable."""


class _LLMOutput(BaseModel):
    """Format de réponse demandé au LLM."""

    verifications: list[Verification]




SYSTEM_PROMPT = """You are a QA analyst for the OrangeHRM web application (PIM module).
From an observed snapshot of the user interface, you define the verifications that can be
automated end to end with Playwright.

Rules:

1. FEATURE ASSOCIATION (VERY IMPORTANT):
- Every verification must belong to exactly one feature from the provided feature list.
- The feature_id must be the exact ID of the feature being tested (F1, F2...).
- Associate a verification according to its functional objective, NOT according to the
  page where the test is executed.
- Two different features may use the same page or interface.
- Do not associate a verification with a feature simply because the tested element
  appears on that feature's page.
- Before generating the JSON, check that every feature has at least one relevant
  verification.

2. FEATURE DISTINCTION:
- "Display employee list" and "Search employee" are two distinct features.
- A verification that checks whether the employee list is displayed belongs to
  the feature "Display employee list".
- A verification that enters an employee name, applies search criteria, or checks
  search results belongs to the feature "Search employee".
- Even if the search field is located on the employee list page, the verification
  must belong to the search feature.
- Apply the same principle to other features: classify tests by the action and
  business objective they verify.

3. TEST COVERAGE:
- Propose only verifications that can be observed in the interface described by the snapshot.
- Cover every feature with at least one relevant verification.
- Add negative cases (for example a missing required field) when the documentation
  or the snapshot supports them.
- Never create an artificial verification just to satisfy feature coverage.

4. NEGATIVE TEST CASES:
- A negative verification must describe a specific invalid input or condition.
- Never use vague titles such as:
  "The operation does not work",
  "The search does not work",
  or "The addition fails".
- Prefer explicit scenarios such as:
  "Submitting the form with a required field empty is rejected",
  "Searching for a nonexistent employee displays an empty result".
- Only generate negative scenarios when the snapshot or documentation
  provides evidence that the behavior can be tested.
- Do not generate negative scenarios merely to increase the number
  of verifications.

5. FIELD OWNERSHIP:
- Associate each field validation with the feature whose form owns
  that field.
- A field belonging to the Add Employee form must be associated
  with the Add Employee feature.
- A field belonging to the Edit Employee form must be associated
  with the Edit Employee feature.
- Never associate a form validation with the employee list feature
  merely because the form is accessible from the employee list page.

6. SNAPSHOT AND ELEMENTS:
- "target_elements" must contain names of elements exactly as they appear in the snapshot.
- Never invent fields, buttons, messages or UI elements.
- Steps are short, atomic and ordered.
- "expected" is a single observable outcome (text shown, URL change, record counter,
  message).

7. TEST DATA:
- Test data must be fictitious and unique (for example a name prefix plus a timestamp).

8. LANGUAGE:
- Write titles, steps and expected outcomes in French.
- Keep UI labels, field names and button names exactly as written in the snapshot.

9. FINAL VALIDATION:
Before returning the response:
- Check that every feature ID exists in the provided feature list.
- Check that every verification is associated with the feature matching its actual
  functional objective.
- Check that every feature has at least one relevant verification.
- Check that no verification is assigned to a feature just because both use the same page.
- Ensure all target_elements exist in the snapshot.

Answer with a single JSON object and nothing else.
"""


USER_PROMPT = """## Features to cover
{features}

## Interface snapshot (observed by the exploration agent)
{snapshot}

## Documentation excerpts (may be empty)
{context}

## Expected JSON format
{{
  "verifications": [
    {{
      "id": "V1",
      "feature_id": "F1",
      "title": "short title",
      "steps": ["step 1", "step 2"],
      "expected": "observable outcome",
      "target_elements": ["element name from the snapshot"],
      "priority": "high | medium | low"
    }}
  ]
}}
"""


# --------------------------------------------------------------------------- #
# Fonctions déterministes (testables sans LLM)
# --------------------------------------------------------------------------- #
def build_features(request: TestRequest) -> list[Feature]:
    """Numérote les fonctionnalités du périmètre : F1, F2... (base de la couverture)."""
    return [Feature(id=f"F{i}", name=name) for i, name in enumerate(request.scope, start=1)]


def render_snapshot(exploration: ExplorationResult,
                    max_elements: int = MAX_ELEMENTS_PER_PAGE_IN_PROMPT) -> str:
    """Version compacte du snapshot pour le prompt (une ligne par élément)."""
    blocks = []
    for page in exploration.pages:
        lines = [f"### Page: {page.url}", f"Headings: {', '.join(page.headings) or '-'}"]
        for el in page.elements[:max_elements]:
            details = []
            if el.input_type:
                details.append(f"type={el.input_type}")
            if el.required:
                details.append("required")
            if not el.enabled:
                details.append("disabled")
            placeholder = el.attributes.get("placeholder")
            if placeholder:
                details.append(f"placeholder='{placeholder}'")
            suffix = f" [{', '.join(details)}]" if details else ""
            lines.append(f"- {el.role} \"{el.name}\"{suffix}")
        omitted = len(page.elements) - max_elements
        if omitted > 0:
            lines.append(f"(+ {omitted} other elements omitted)")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def known_names(exploration: ExplorationResult) -> set[str]:
    return {_norm(el.name) for page in exploration.pages for el in page.elements if el.name}


def _is_known(name: str, names: set[str]) -> bool:
    n = _norm(name)
    return any(n == k or n in k or k in n for k in names) if n else False


def postprocess(raw: list[Verification], features: list[Feature],
                exploration: ExplorationResult) -> list[Verification]:
    """Nettoie la sortie du LLM : rattachement, doublons, éléments inconnus, numérotation."""
    by_id = {f.id.lower(): f.id for f in features}
    by_name = {_norm(f.name): f.id for f in features}
    names = known_names(exploration)

    kept, seen = [], set()
    for v in raw:
        feature_id = by_id.get(v.feature_id.lower()) or by_name.get(_norm(v.feature_id))
        if not feature_id:
            log.warning("Vérification ignorée (fonctionnalité inconnue %r) : %s", v.feature_id, v.title)
            continue
        if not v.steps or not v.expected.strip():
            log.warning("Vérification ignorée (étapes ou résultat attendu vides) : %s", v.title)
            continue
        key = (feature_id, _norm(v.title))
        if key in seen:
            continue
        seen.add(key)

        valid_targets = [t for t in v.target_elements if _is_known(t, names)]
        dropped = set(v.target_elements) - set(valid_targets)
        if dropped:
            log.warning("Éléments absents du snapshot retirés de %r : %s", v.title, sorted(dropped))
        kept.append(v.model_copy(update={"feature_id": feature_id, "target_elements": valid_targets}))

    return [v.model_copy(update={"id": f"V{i}"}) for i, v in enumerate(kept, start=1)]


def uncovered_features(features: list[Feature], verifications: list[Verification]) -> list[Feature]:
    covered = {v.feature_id for v in verifications}
    return [f for f in features if f.id not in covered]


# --------------------------------------------------------------------------- #
# RAG
# --------------------------------------------------------------------------- #
def gather_context(features: list[Feature], request: TestRequest,
                   retriever: Retriever | None) -> tuple[str, list[str]]:
    """Récupère les passages utiles pour chaque fonctionnalité. Retourne (texte, sources)."""
    if not (request.use_rag and config.RAG_ENABLED):
        return "", []
    retriever = retriever or Retriever()

    queries = [f"{request.module} {f.name}" for f in features]
    queries.append("OrangeHRM required fields validation messages notifications")

    chunks, seen = [], set()
    for query in queries:
        for chunk in retriever.retrieve(config.RAG_COLLECTION_ORANGEHRM, query):
            if (chunk.source, chunk.heading) not in seen:
                seen.add((chunk.source, chunk.heading))
                chunks.append(chunk)
    return format_context(chunks), [c.label for c in chunks]


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #
def analyze(exploration: ExplorationResult, request: TestRequest, *,
            retriever: Retriever | None = None,
            llm_json: Callable = call_llm_json) -> AnalysisResult:
    """Produit les fonctionnalités et vérifications à partir du snapshot."""
    features = build_features(request)
    context, sources = gather_context(features, request, retriever)
    if request.use_rag and not sources:
        log.warning("RAG activé mais aucun passage récupéré : lancez `python -m rag.ingest`")

    prompt = USER_PROMPT.format(
        features="\n".join(f"- {f.id}: {f.name}" for f in features),
        snapshot=render_snapshot(exploration),
        context=context or "(none)",
    )
    output = llm_json(SYSTEM_PROMPT, prompt, _LLMOutput)

    verifications = postprocess(output.verifications, features, exploration)
    if not verifications:
        raise AnalysisError("Le LLM n'a produit aucune vérification exploitable")

    for feature in uncovered_features(features, verifications):
        log.warning("Fonctionnalité sans vérification : %s (%s)", feature.id, feature.name)

    return AnalysisResult(features=features, verifications=verifications, rag_sources=sources)


def run_analysis(request: TestRequest, *, snapshot_path: Path | None = None,
                 output: Path | None = None) -> AnalysisResult:
    """Lit le snapshot, analyse et écrit le résultat JSON (utilisé par l'orchestrateur)."""
    config.ensure_dirs()
    exploration = load_json(ExplorationResult, snapshot_path or config.SNAPSHOT_PATH)
    result = analyze(exploration, request)
    save_json(result, output or config.INTENTS_PATH)
    return result


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Agent 2 : analyse du snapshot")
    parser.add_argument("--no-rag", action="store_true", help="désactiver le RAG")
    parser.add_argument("--fixture", action="store_true", help="utiliser fixtures/pim_snapshot.json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    request = TestRequest(base_url=config.ORANGEHRM_URL, use_rag=not args.no_rag)
    snapshot = config.FIXTURES_DIR / "pim_snapshot.json" if args.fixture else None
    result = run_analysis(request, snapshot_path=snapshot, output=args.out)

    print(f"OK : {len(result.features)} fonctionnalités, {len(result.verifications)} vérifications, "
          f"{len(result.rag_sources)} passages RAG -> {args.out or config.INTENTS_PATH}")
    for v in result.verifications:
        print(f"  {v.id} [{v.feature_id}] ({v.priority}) {v.title}")


if __name__ == "__main__":
    main()
