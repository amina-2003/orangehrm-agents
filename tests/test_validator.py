import pytest

import schemas
from agents import validator as V

GOOD = """import { test, expect } from '@playwright/test';
import { login } from '../tests_e2e/helpers';

test('V1: Ajout', async ({ page }) => {
  await login(page);
  await page.goto('web/index.php/pim/addEmployee');
  await page.getByPlaceholder('First Name').fill('Test');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page).toHaveURL(/viewPersonalDetails/);
});
"""


@pytest.fixture
def env(tmp_path, exploration):
    def make(code, name="T1.spec.ts", tsc=None, attempt=0, **kw):
        path = tmp_path / name
        if code is not None:
            path.write_text(code, encoding="utf-8")
        validator = V.Validator(generated_dir=tmp_path, exploration_provider=lambda: exploration,
                                tsc_runner=lambda: tsc or {}, **kw)
        test = schemas.GeneratedTest(test_id=name.split(".")[0], verification_id="V1", feature_id="F1",
                                     file_path=str(path), attempt=attempt)
        return validator, test, validator.validate([test])[0]
    return make


def failed(report):
    return {c.name for c in report.checks if not c.passed}


def test_good_script_is_valid(env):
    _, _, report = env(GOOD)
    assert report.valid and report.errors == [] and report.assertion_count == 1
    assert [c.name for c in report.checks] == ["structure", "syntax", "imports", "locators", "assertions"]


def test_missing_file(env):
    _, _, report = env(None)
    assert not report.valid and "structure" in failed(report)


def test_structure_problems(env):
    assert "structure" in failed(env("const a = 1;")[2])
    assert "structure" in failed(env("// GENERATION FAILED: hors service\n")[2])
    assert "structure" in failed(env("import { test, expect } from '@playwright/test';\n")[2])   # pas de test()


def test_tsc_errors_are_attributed_to_the_right_file(env):
    _, _, report = env(GOOD, tsc={"T1.spec.ts": ["ligne 4 TS2322 : Type 'string'..."], "autre.spec.ts": ["x"]})
    assert failed(report) == {"syntax"} and "TS2322" in report.errors[0]
    assert env(GOOD, tsc={"autre.spec.ts": ["x"]})[2].valid


def test_forbidden_imports(env):
    bad = GOOD.replace("import { login }", "import * as fs from 'fs';\nimport { login }")
    assert "imports" in failed(env(bad)[2])
    assert "imports" in failed(env(GOOD + "\nconst x = await import('axios');\n")[2])


def test_locator_absent_from_snapshot_is_refused(env):
    bad = GOOD.replace("name: 'Save'", "name: 'Bouton inventé'")
    report = env(bad)[2]
    assert failed(report) == {"locators"} and "Bouton inventé" in report.errors[0]
    assert env(GOOD.replace("'First Name'", "'Nom inventé'"))[2].errors


def test_regex_names_and_toast_texts_are_not_checked(env):
    code = GOOD + "\nawait expect(page.getByText('Successfully Saved')).toBeVisible();\n" \
                  "await page.getByRole('button', { name: /save/i }).click();\n"
    assert env(code)[2].valid


@pytest.mark.parametrize("snippet", ["await page.waitForTimeout(2000);", "await page.locator('//div').click();",
                                     "const e = await page.$('div');"])
def test_forbidden_patterns_in_locators_check(env, snippet):
    assert "locators" in failed(env(GOOD + snippet)[2])


def test_no_assertion_or_empty_assertion(env):
    assert "assertions" in failed(env(GOOD.replace("await expect(page).toHaveURL(/viewPersonalDetails/);", ""))[2])
    assert "assertions" in failed(env(GOOD + "\nexpect(true).toBeTruthy();\n")[2])
    assert "assertions" in failed(env(GOOD + "\nexpect(await page.isVisible('a')).toBe(true);\n")[2])
    assert "assertions" in failed(env(GOOD + "\ntest.skip(true);\n")[2])


@pytest.mark.skip(reason="Règle rétablie quand l'Agent 6 (repairer) existera")
def test_repaired_script_cannot_weaken_assertions(env, tmp_path):
    (tmp_path / "T1.spec.ts").write_text(GOOD, encoding="utf-8")
    weak = GOOD.replace("toHaveURL(/viewPersonalDetails/)", "toBeVisible()").replace("expect(page)", "expect(page.locator('body'))")
    report = env(weak, name="T1.r1.spec.ts", attempt=1)[2]
    assert "assertions" in failed(report) and "affaiblie" in " ".join(report.errors)


def test_repaired_script_with_new_locator_is_accepted(env, tmp_path):
    (tmp_path / "T1.spec.ts").write_text(GOOD.replace("name: 'Save'", "name: 'Cancel'"), encoding="utf-8")
    assert env(GOOD, name="T1.r1.spec.ts", attempt=1)[2].valid


def test_errors_are_kept_for_the_generator(env):
    validator, test, _ = env(GOOD.replace("name: 'Save'", "name: 'Bouton inventé'"))
    assert "Bouton inventé" in validator.errors["T1"][0]


def test_without_snapshot_locator_check_is_lenient(tmp_path):
    path = tmp_path / "T1.spec.ts"
    path.write_text(GOOD.replace("name: 'Save'", "name: 'Inconnu'"), encoding="utf-8")
    validator = V.Validator(generated_dir=tmp_path, exploration_provider=lambda: None, tsc_runner=lambda: {})
    test = schemas.GeneratedTest(test_id="T1", verification_id="V1", feature_id="F1", file_path=str(path))
    assert validator.validate([test])[0].valid


def test_empty_batch_does_not_run_tsc():
    def boom():
        raise AssertionError("tsc ne doit pas être lancé")

    assert V.Validator(tsc_runner=boom).validate([]) == []