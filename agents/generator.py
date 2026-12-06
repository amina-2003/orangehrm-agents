"""Agent 3 : Génération.

Rôle (document d'architecture) : transformer chaque vérification de l'Agent 2 en
script Playwright TypeScript (`.spec.ts`), avec actions, locators et assertions.
Il s'appuie sur le snapshot de l'Agent 1 (les vrais éléments de l'interface) et,
si le RAG est actif, sur les bonnes pratiques Playwright indexées.

Principes :
- un fichier par vérification : `Vn` donne `Tn`, écrit dans `generated_tests/Tn.spec.ts` ;
- la connexion passe par l'aide `login(page)` de `tests_e2e/helpers.ts` (moins d'erreurs possibles) ;
- l'agent retourne TOUJOURS un `GeneratedTest` par vérification, même si le LLM échoue
  (fichier marqué `GENERATION FAILED`, refusé par l'Agent 4) : la boucle de l'orchestrateur
  reste ainsi bornée ;
- lors d'une régénération, les erreurs de l'Agent 4 et la version précédente sont renvoyées au LLM.

Usage :
    python -m agents.generator            # lit artifacts/test_intents.json
    python -m agents.generator --no-rag
"""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path
from typing import Callable

import config
from llm import LLMError, call_llm
from rag.retriever import Retriever, format_context
from schemas import (
    AnalysisResult,
    ExplorationResult,
    GeneratedTest,
    TestRequest,
    UIElement,
    Verification,
    load_json,
)

log = logging.getLogger(__name__)

PROMPT_VERSION = "generator-v1"
HELPER_IMPORT = "import { login } from '../tests_e2e/helpers';"
PW_IMPORT = "import { test, expect } from '@playwright/test';"

SYSTEM_PROMPT = """You write Playwright Test (TypeScript) end-to-end tests for the OrangeHRM web application.
Write ONE test file for the verification you are given.

Rules:
- The file starts with exactly these two imports and no other import:
    import { test, expect } from '@playwright/test';
    import { login } from '../tests_e2e/helpers';
- Exactly one top-level test: test('<verification id>: <title>', async ({ page }) => { ... });
  Its first statement is `await login(page);`.
- URLs are relative to the base URL and have NO leading slash,
  e.g. await page.goto('web/index.php/pim/addEmployee');
- Use only the elements listed under "Elements" and the suggested locators. Prefer
  getByRole / getByPlaceholder / getByLabel. Never use XPath. Never invent an element.
- Use web-first assertions (await expect(locator).toBeVisible(), toHaveText, toHaveValue, toHaveURL ...).
  The test MUST contain at least one assertion that checks the expected outcome of the verification.
- Never use waitForTimeout, expect(await ...), test.skip or try/catch.
- Test data must be fictitious and unique, e.g. const firstName = 'Test' + Date.now();
- Do not read files, call the network or print secrets.
- Answer with the complete file in a single ```typescript code block and nothing else.
"""

USER_PROMPT = """## Verification
id: {id}
feature: {feature}
title: {title}
steps:
{steps}
expected outcome: {expected}

## Pages of the application (paths relative to the base URL)
{pages}

## Elements (role "name" -> suggested locator)
{elements}

## Playwright best-practice excerpts (may be empty)
{context}
{feedback}"""

FEEDBACK_PROMPT = """
## Your previous attempt was refused by the validator. Fix these problems
{errors}

Previous version:
```typescript
{previous}
```
"""


# --------------------------------------------------------------------------- #
# Fonctions déterministes
# --------------------------------------------------------------------------- #
def test_id_for(verification: Verification) -> str:
    """Convention commune avec l'orchestrateur : V3 -> T3."""
    return "T" + verification.id.lstrip("Vv")


def relative_url(url: str) -> str:
    """URL absolue -> chemin relatif à l'adresse de base, sans « / » initial."""
    base = config.ORANGEHRM_URL.rstrip("/")
    return (url[len(base):] if url.startswith(base) else url).lstrip("/")


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def select_elements(exploration: ExplorationResult | None, targets: list[str],
                    limit: int = 30, minimum: int = 12) -> list[UIElement]:
    """Éléments à montrer au LLM : ceux visés par la vérification, complétés si trop peu."""
    if exploration is None:
        return []
    wanted = [_norm(t) for t in targets if t.strip()]
    elements = [e for p in exploration.pages for e in p.elements]
    def dedupe(items):
        return list({(e.name, e.locator_hint): e for e in items}.values())

    chosen = dedupe(e for e in elements if any(w == _norm(e.name) or w in _norm(e.name) or _norm(e.name) in w
                                               for w in wanted))
    if len(chosen) < minimum:                      # compléter avec les champs et boutons (pas les liens du menu)
        extra = dedupe(e for e in elements if e.role not in ("link", "menuitem"))
        chosen = dedupe(chosen + [e for e in extra if e not in chosen][: minimum - len(chosen)])
    return chosen[:limit]


def extract_code(text: str) -> str:
    """Isole le code d'une réponse (bloc ```typescript ... ``` ou texte brut)."""
    match = re.search(r"```(?:typescript|ts)?[ \t]*\n(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return (match.group(1) if match else text).strip()


def normalize_script(code: str) -> str:
    """Garantit les importations attendues, sans modifier le reste du script."""
    lines = []
    if not re.search(r"import\s*\{[^}]*\btest\b[^}]*\}\s*from\s*['\"]@playwright/test['\"]", code):
        lines.append(PW_IMPORT)
    if "login(" in code and "tests_e2e/helpers" not in code:
        lines.append(HELPER_IMPORT)
    return "\n".join(lines + [code]).strip() + "\n"


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #
class Generator:
    def __init__(self, *, exploration_provider: Callable[[], ExplorationResult | None] | None = None,
                 retriever: Retriever | None = None, llm: Callable[[str, str], str] = call_llm,
                 generated_dir: Path | None = None,
                 feedback: Callable[[str], list[str]] | None = None):
        self._exploration_provider = exploration_provider
        self.retriever = retriever
        self.llm = llm
        self.generated_dir = Path(generated_dir or config.GENERATED_DIR)
        self.feedback = feedback            # test_id -> erreurs de l'Agent 4 (ex. validator.errors.get)

    # -- API orchestrateur -------------------------------------------------- #
    def generate(self, analysis: AnalysisResult, request: TestRequest,
                 todo: list[Verification]) -> list[GeneratedTest]:
        exploration = self._exploration()
        features = {f.id: f.name for f in analysis.features}
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        return [self._generate_one(v, features.get(v.feature_id, v.feature_id), exploration, request)
                for v in todo]

    # -- interne ------------------------------------------------------------ #
    def _exploration(self) -> ExplorationResult | None:
        try:
            if self._exploration_provider:
                return self._exploration_provider()
            if config.SNAPSHOT_PATH.exists():
                return load_json(ExplorationResult, config.SNAPSHOT_PATH)
        except Exception as exc:
            log.warning("Snapshot illisible (%s) : génération sans éléments d'interface", exc)
        return None

    def _best_practices(self, verification: Verification, request: TestRequest) -> str:
        if not (request.use_rag and config.RAG_ENABLED):
            return ""
        query = f"playwright {verification.title} " + " ".join(verification.steps)
        chunks = (self.retriever or Retriever()).retrieve(config.RAG_COLLECTION_PLAYWRIGHT, query)
        return format_context(chunks)

    def _generate_one(self, v: Verification, feature: str, exploration, request: TestRequest) -> GeneratedTest:
        tid = test_id_for(v)
        target = self.generated_dir / f"{tid}.spec.ts"
        context = self._best_practices(v, request)

        errors = (self.feedback(tid) if self.feedback else []) or []
        feedback = ""
        if errors and target.exists():
            feedback = FEEDBACK_PROMPT.format(errors="\n".join(f"- {e}" for e in errors),
                                              previous=target.read_text(encoding="utf-8"))

        elements = select_elements(exploration, v.target_elements)
        prompt = USER_PROMPT.format(
            id=v.id, feature=feature, title=v.title,
            steps="\n".join(f"{i}. {s}" for i, s in enumerate(v.steps, 1)), expected=v.expected,
            pages="\n".join(f"- {relative_url(p.url)}  ({', '.join(p.headings[-1:])})" for p in exploration.pages)
                  if exploration else "(snapshot unavailable)",
            elements="\n".join(f'- {e.role} "{e.name}" -> {e.locator_hint}' for e in elements) or "(none)",
            context=context or "(none)", feedback=feedback)

        try:
            code = normalize_script(extract_code(self.llm(SYSTEM_PROMPT, prompt)))
        except LLMError as exc:
            log.warning("Génération %s impossible : %s", tid, exc)
            code = f"// GENERATION FAILED: {str(exc)[:200]}\n"

        target.write_text(code, encoding="utf-8")
        shown = str(target.relative_to(config.ROOT_DIR)) if target.is_relative_to(config.ROOT_DIR) else str(target)
        log.info("Génération %s : %s (%d lignes)", tid, shown, code.count("\n"))
        return GeneratedTest(test_id=tid, verification_id=v.id, feature_id=v.feature_id, file_path=shown,
                             prompt_version=PROMPT_VERSION, rag_used=bool(context), attempt=0)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description="Agent 3 : générer les scripts Playwright")
    p.add_argument("--no-rag", action="store_true")
    p.add_argument("--only", nargs="*", help="ids de vérifications à générer (ex. V1 V3)")
    args = p.parse_args()

    config.ensure_dirs()
    analysis = load_json(AnalysisResult, config.INTENTS_PATH)
    todo = [v for v in analysis.verifications if not args.only or v.id in args.only]
    request = TestRequest(base_url=config.ORANGEHRM_URL, use_rag=not args.no_rag)
    for t in Generator().generate(analysis, request, todo):
        print(f"{t.test_id} -> {t.file_path}")


if __name__ == "__main__":
    main()
