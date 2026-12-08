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

PROMPT_VERSION = "generator-v2"
HELPERS = ["login", "uniqueId", "createEmployee", "searchById", "deleteEmployeeById", "employeeIdInput"]
HELPER_IMPORT = "import { login } from '../tests_e2e/helpers';"
PW_IMPORT = "import { test, expect } from '@playwright/test';"

SYSTEM_PROMPT = """You write Playwright Test (TypeScript) end-to-end tests for the OrangeHRM web application.
Write ONE test file for the verification you are given.

Rules:
- The only imports allowed are:
    import { test, expect } from '@playwright/test';
    import { login, ... } from '../tests_e2e/helpers';   // list only the helpers you really use
- Exactly one top-level test: test('<verification id>: <title>', async ({ page }) => { ... });
  Its first statement is `await login(page);`.
- Helpers available (use them instead of rewriting these flows):
    login(page)                                  log in
    uniqueId(): string                           unique 8-digit fictitious employee id
    createEmployee(page, firstName, lastName, id)  create an employee through the UI; ends on his edit page
    searchById(page, id)                         open the employee list filtered on that Employee Id
    deleteEmployeeById(page, id)                 delete that employee (cleanup)
    employeeIdInput(page)                        the 'Employee Id' input (add form or list filter)
- URLs are relative to the base URL and have NO leading slash,
  e.g. await page.goto('web/index.php/pim/addEmployee');
- Use only the elements listed under "Elements" and the suggested locators. Prefer
  getByRole / getByPlaceholder / getByLabel. Never use XPath. Never invent an element.
- Use web-first assertions (await expect(locator).toBeVisible(), toHaveText, toHaveValue, toHaveURL ...).
  The test MUST contain at least one assertion that checks the expected outcome of the verification.
- Never use waitForTimeout, expect(await ...), test.skip or catch. try/finally is allowed ONLY to run the cleanup.
- Test data must be fictitious and unique: const id = uniqueId(); const firstName = 'Demo' + id;
- A test that creates data must delete it: createEmployee(...); try { ...checks... } finally { await deleteEmployeeById(page, id); }
- Check a real outcome (a created/changed value, a message, a count), not only that an element is visible.
- Do not read files, call the network or print secrets.
- Answer with the complete file in a single ```typescript code block and nothing else.

Facts about the OrangeHRM interface (always true, follow them):
- The UI is in ENGLISH. Never assert French text. Use only English texts in assertions.
- Use ONLY the elements listed under the page where the test happens. An element listed under
  another page does not exist on this page (e.g. 'Type for hints...' belongs to the employee list only).
- Employee list table: it has a HEADER row and data rows. Never use locator('.oxd-table-row') alone
  (it matches 2+ elements). Data rows: page.locator('.oxd-table-body .oxd-table-row'), then .first().
  Open an employee by clicking a data row; there is no 'Personal Details' link in the list.
- Searching an unknown employee shows the text 'No Records Found'.
- Empty required field: the message under the field is exactly 'Required'
  (page.locator('.oxd-input-field-error-message').first()).
- A successful save shows the toast 'Successfully Updated' (edit) or 'Successfully Saved' (add).
- Inputs: use toHaveValue, never toHaveText. Buttons are 'Save', 'Search', 'Reset', 'Add'. No other buttons exist.
- Edit page URL: web/index.php/pim/viewPersonalDetails/empNumber/<n>. Every URL starts with web/index.php/.
- The 'Upgrade' button in the top bar is an advertisement: never click it.
- On the edit page the form fills in AFTER it opens: before typing, wait for the loaded value, e.g.
  await expect(page.getByPlaceholder('Last Name')).toHaveValue('Before');

Idioms (reuse them):
  const row = page.locator('.oxd-table-body .oxd-table-row').filter({ hasText: id });
  await expect(row).toHaveCount(1);
  await expect(page.getByText('No Records Found').first()).toBeVisible();
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.locator('.oxd-input-field-error-message')).toHaveText(['Required', 'Required']);
  await expect(page.getByText('Successfully Updated').first()).toBeVisible();
  await page.reload(); await expect(page.getByPlaceholder('Last Name')).toHaveValue(newLastName);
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


def format_elements_by_page(exploration: ExplorationResult | None, chosen: list[UIElement]) -> str:
    """Éléments regroupés PAR PAGE : le LLM ne doit pas utiliser un élément d'une page sur une autre."""
    if exploration is None or not chosen:
        return "(none)"
    keys = {(e.name, e.locator_hint) for e in chosen}
    blocks = []
    for page in exploration.pages:
        lines = [f'- {e.role} "{e.name}" -> {e.locator_hint}'
                 for e in page.elements if (e.name, e.locator_hint) in keys]
        if lines:
            blocks.append(f"### Page: {relative_url(page.url)}\n" + "\n".join(lines))
    return "\n\n".join(blocks) or "(none)"


def extract_code(text: str) -> str:
    """Isole le code d'une réponse (bloc ```typescript ... ``` ou texte brut)."""
    match = re.search(r"```(?:typescript|ts)?[ \t]*\n(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return (match.group(1) if match else text).strip()


_GOTO_RELATIVE = re.compile(r"""(page\.goto\(\s*)(['"])(?!/?web/index\.php/|https?:|[^'"]*.html)/?([^'"]*)\2""")
_BARE_ROW = re.compile(r"""locator\(\s*(['"])\.oxd-table-row\1\s*\)""")
_HINTS_INPUT = re.compile(r"""(getByPlaceholder\(\s*(['"])Type for hints\.\.\.\2\s*\))(?!\s*\.(?:first|nth|last)\()""")


def fix_known_mistakes(code: str) -> str:
    """Corrections déterministes des erreurs récurrentes du LLM sur OrangeHRM (le prompt ne suffit pas
    toujours avec un petit modèle) : préfixe d'URL, ligne d'en-tête du tableau, champ en double."""
    code = re.sub(r"""(page\.goto\(\s*['"])/(web/index\.php/)""", r"\1\2", code)
    code = _GOTO_RELATIVE.sub(lambda m: f"{m.group(1)}{m.group(2)}web/index.php/{m.group(3)}{m.group(2)}", code)
    code = _BARE_ROW.sub("locator('.oxd-table-body .oxd-table-row')", code)
    return _HINTS_INPUT.sub(r"\1.first()", code)


_HELPER_IMPORT_LINE = re.compile(r"""^[ \t]*import\s*\{[^}]*\}\s*from\s*['"]\.\./tests_e2e/helpers['"]\s*;?[ \t]*\n?""", re.M)


def normalize_script(code: str) -> str:
    """Garantit les importations attendues et corrige les erreurs connues du LLM.

    L'import des aides est reconstruit d'après ce que le script utilise vraiment : ni oubli, ni import inutile."""
    code = fix_known_mistakes(code)
    body = _HELPER_IMPORT_LINE.sub("", code)
    used = [h for h in HELPERS if re.search(rf"\b{h}\b", body)]
    pw = re.search(r"^[ \t]*import\s*\{[^}]*\btest\b[^}]*\}\s*from\s*['\"]@playwright/test['\"]\s*;?[ \t]*\n?", body, re.M)
    lines = [pw.group(0).strip() if pw else PW_IMPORT]
    if pw:
        body = body[:pw.start()] + body[pw.end():]
    if used:
        lines.append(f"import {{ {', '.join(used)} }} from '../tests_e2e/helpers';")
    return "\n".join(lines + [body.strip()]).strip() + "\n"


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
            elements=format_elements_by_page(exploration, elements),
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