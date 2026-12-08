"""Tests de bout en bout des agents 4 et 5 avec le VRAI tsc et le VRAI Playwright.

Ils n'ont pas besoin d'OrangeHRM : une petite page locale sert de cible. Ils sont ignorés
si `npm install` n'a pas été fait dans tests_e2e (ou si le navigateur est absent).
"""

import functools
import http.server
import threading
import uuid

import pytest

import schemas
from agents.executor import Executor
from agents.validator import Validator

pytestmark = pytest.mark.e2e

PAGE = "<html><body><h1>Hello OrangeHRM</h1><button>Go</button></body></html>"
PASSING = """import { test, expect } from '@playwright/test';
test('V1: page', async ({ page }) => {
  await page.goto('hello.html');
  await expect(page.getByRole('heading', { name: 'Hello OrangeHRM' })).toBeVisible();
});
"""
FAILING_ASSERT = PASSING.replace("Hello OrangeHRM' })", "Texte absent' })")
FAILING_LOCATOR = PASSING.replace("await expect(page.getByRole('heading', { name: 'Hello OrangeHRM' })).toBeVisible();",
                                  "await page.getByRole('button', { name: 'Absent' }).click();\n  await expect(page).toHaveURL(/x/);")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    (root / "hello.html").write_text(PAGE, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def generated(tmp_path, code, name="T1.spec.ts", attempt=0):
    path = tmp_path / name
    path.write_text(code, encoding="utf-8")
    return schemas.GeneratedTest(test_id=name.split(".")[0], verification_id="V1", feature_id="F1",
                                 file_path=str(path), attempt=attempt)


def execute(e2e_dir, tmp_path, site, *tests):
    return Executor(e2e_dir=e2e_dir, output_dir=tmp_path / "out", timeout_s=120,
                    extra_env={"ORANGEHRM_URL": site, "TEST_TIMEOUT_MS": "6000"}).execute(list(tests))


def test_executor_passed_failed_and_error(e2e_dir, chromium_path, site, tmp_path):
    ok, bad_assert, bad_locator = (generated(tmp_path, PASSING, "T1.spec.ts"),
                                   generated(tmp_path, FAILING_ASSERT, "T2.spec.ts"),
                                   generated(tmp_path, FAILING_LOCATOR, "T3.spec.ts"))
    r1, r2, r3 = execute(e2e_dir, tmp_path, site, ok, bad_assert, bad_locator)

    assert r1.status == schemas.TestStatus.PASSED and r1.duration_ms > 0
    assert r2.status == schemas.TestStatus.FAILED and "expect(" in r2.error_message
    assert r2.trace_path and r2.screenshot_path                       # preuves conservées pour l'Agent 6
    assert r3.status == schemas.TestStatus.ERROR and "Absent" in r3.error_message


def test_executor_reports_compile_errors(e2e_dir, chromium_path, site, tmp_path):
    (r,) = execute(e2e_dir, tmp_path, site, generated(tmp_path, "import { test } from '@playwright/test';\ntest('x', async ({ page }) => { const = ; });\n"))
    assert r.status == schemas.TestStatus.ERROR and r.error_message


def test_validator_with_real_tsc(e2e_dir):
    gen = e2e_dir.parent / "generated_tests"
    gen.mkdir(exist_ok=True)
    tag = uuid.uuid4().hex[:6]
    files = {
        f"zz{tag}a.spec.ts": ("import { test, expect } from '@playwright/test';\nimport { login } from '../tests_e2e/helpers';\n"
                              "test('ok', async ({ page }) => {\n  await login(page);\n  await expect(page).toHaveURL(/x/);\n});\n"),
        f"zz{tag}b.spec.ts": ("import { test, expect } from '@playwright/test';\n"
                              "test('typage', async ({ page }) => {\n  const n: number = 'oops';\n  await expect(page).toHaveURL(/x/);\n});\n"),
        f"zz{tag}c.spec.ts": ("import { test, expect } from '@playwright/test';\nimport * as fs from 'fs';\n"
                              "test('import', async ({ page }) => {\n  await expect(page).toHaveURL(/x/);\n});\n"),
    }
    try:
        tests = []
        for name, code in files.items():
            (gen / name).write_text(code, encoding="utf-8")
            tests.append(schemas.GeneratedTest(test_id=name.split(".")[0], verification_id="V", feature_id="F",
                                               file_path=str(gen / name)))
        validator = Validator(e2e_dir=e2e_dir, generated_dir=gen, exploration_provider=lambda: None)
        a, b, c = validator.validate(tests)
        assert a.valid, a.errors
        assert not b.valid and "TS2322" in " ".join(b.errors)
        assert not c.valid and "importation non autorisée : fs" in " ".join(c.errors)
    finally:
        for name in files:
            (gen / name).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Chaîne complète : génération -> validation (tsc) -> exécution -> échec -> réparation -> succès
# --------------------------------------------------------------------------- #
def test_full_pipeline_repairs_a_test_broken_by_a_ui_change(e2e_dir, chromium_path, site, tmp_path, fake_embedding):
    from agents.generator import Generator
    from agents.repairer import Repairer
    from orchestrator import graph as g
    from orchestrator.fakes import make_fake_agents
    from rag.history import RepairHistory
    from rag.store import get_client

    def ui(button):
        el = schemas.UIElement(role="button", name=button, tag="button",
                               locator_hint=f"page.getByRole('button', {{ name: '{button}' }})")
        return schemas.ExplorationResult(pages=[schemas.PageSnapshot(url=f"{site}/hello.html", title="t",
                                                                     headings=["Hello OrangeHRM"], elements=[el])])

    known = {"ui": ui("Submit")}            # snapshot périmé : le bouton s'appelait « Submit »
    gen_dir = e2e_dir.parent / "generated_tests"
    gen_dir.mkdir(exist_ok=True)
    script = ("import { test, expect } from '@playwright/test';\n"
              "test('V9001: bouton', async ({ page }) => {\n  await page.goto('hello.html');\n"
              "  await page.getByRole('button', { name: 'Submit' }).click({ timeout: 2000 });\n"
              "  await expect(page.getByRole('heading', { name: 'Hello OrangeHRM' })).toBeVisible();\n});\n")

    def fresh_ui():                         # l'Agent 1 revoit l'interface : le bouton s'appelle « Go »
        known["ui"] = ui("Go")
        return known["ui"]

    fix = {"category": "locator_obsolete", "analysis": "Le bouton a été renommé Go.",
           "changes": [{"old": "name: 'Submit'", "new": "name: 'Go'"}]}
    history = RepairHistory(tmp_path / "h.db", chroma_client=get_client(tmp_path / "chroma"),
                            embedding_function=fake_embedding)
    validator = Validator(e2e_dir=e2e_dir, generated_dir=gen_dir, exploration_provider=lambda: known["ui"])
    generator = Generator(exploration_provider=lambda: known["ui"], llm=lambda s, p: f"```typescript\n{script}```",
                          generated_dir=gen_dir)
    repairer = Repairer(llm_json=lambda s, p, m: m.model_validate(fix), snapshot_provider=fresh_ui,
                        history=history, generated_dir=gen_dir, repairs_dir=tmp_path / "rep", use_rag=False)
    executor = Executor(e2e_dir=e2e_dir, output_dir=tmp_path / "out", timeout_s=120,
                        extra_env={"ORANGEHRM_URL": site, "TEST_TIMEOUT_MS": "8000"})

    agents = make_fake_agents()             # exploration, analyse et évaluation factices
    agents.analyze = lambda exploration, request: schemas.AnalysisResult(
        features=[schemas.Feature(id="F1", name="Bouton")],
        verifications=[schemas.Verification(id="V9001", feature_id="F1", title="bouton", steps=["s"], expected="e")])
    agents.generate, agents.validate, agents.execute = generator.generate, validator.validate, executor.execute
    agents.repair, agents.after_execute = repairer.repair, repairer.after_execute

    try:
        state = g.run_pipeline(agents, schemas.TestRequest(base_url=site, use_rag=False), max_repair=2)
    finally:
        for f in gen_dir.glob("T9001*.spec.ts"):
            f.unlink()

    assert state.trace == ["explore", "analyze", "generate", "validate", "execute",
                           "repair", "validate", "execute", "evaluate"]
    first, second = state.results
    assert first.status == schemas.TestStatus.ERROR and "name: 'Submit'" in first.error_message
    assert second.status == schemas.TestStatus.PASSED and second.attempt == 1
    assert state.repair_attempts == {"T9001": 1}
    (_, record), = history.all_records()                       # le verdict est mémorisé pour le RAG
    assert record.success and record.changes[0].new == "name: 'Go'"
