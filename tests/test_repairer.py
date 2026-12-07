import json

import pytest

import config
import schemas
from agents import repairer as R
from llm import LLMError
from rag.history import RepairHistory

SCRIPT = (config.FIXTURES_DIR / "sample_failing_test.spec.ts").read_text(encoding="utf-8")
ERROR = (config.FIXTURES_DIR / "sample_failing_error.txt").read_text(encoding="utf-8")
FIX = {"category": "locator_obsolete", "analysis": "Le bouton Submit s'appelle maintenant Save.",
       "changes": [{"old": "getByRole('button', { name: 'Submit' })",
                    "new": "getByRole('button', { name: 'Save', exact: true })"}]}


# ---------- garde-fous déterministes ----------
def test_assertion_signature_ignores_locator_but_keeps_expected_values():
    sig = R.assertion_signature(SCRIPT)
    assert sig == [("toHaveURL", "/viewPersonalDetails/"), ("toHaveValue", "firstName")]


def test_signature_handles_parentheses_in_strings_and_not():
    code = "await expect(page.getByText('Saved (ok)')).not.toBeVisible();"
    assert R.assertion_signature(code) == [("not.toBeVisible", "")]


def test_locator_change_preserves_assertions():
    after = SCRIPT.replace("input[name=\"firstName\"]", "#first")
    assert R.assertions_preserved(SCRIPT, after)


def test_removing_weakening_or_editing_an_assertion_is_detected():
    assert not R.assertions_preserved(SCRIPT, SCRIPT.replace("  await expect(page).toHaveURL(/viewPersonalDetails/);\n", ""))
    assert not R.assertions_preserved(SCRIPT, SCRIPT.replace("toHaveValue(firstName)", "toBeVisible()"))
    assert not R.assertions_preserved(SCRIPT, SCRIPT.replace("/viewPersonalDetails/", "/pim/"))


def test_adding_an_assertion_is_allowed():
    assert R.assertions_preserved(SCRIPT, SCRIPT + "\nawait expect(page.getByText('x')).toBeVisible();")


def test_apply_changes_rejects_hallucinated_and_forbidden():
    changes = [schemas.LocatorChange(old="getByRole('button', { name: 'Submit' })", new="getByRole('button', { name: 'Save' })"),
               schemas.LocatorChange(old="n'existe pas", new="x"),
               schemas.LocatorChange(old="'Last Name'", new="'Last Name'); await page.waitForTimeout(5000"),
               schemas.LocatorChange(old="", new="x")]
    out, applied, rejected = R.apply_changes(SCRIPT, changes)
    assert len(applied) == 1 and len(rejected) == 3 and "'Save'" in out and "waitForTimeout" not in out


# ---------- agent ----------
@pytest.fixture
def env(tmp_path, exploration):
    script = tmp_path / "T2.spec.ts"
    script.write_text(SCRIPT, encoding="utf-8")
    test = schemas.GeneratedTest(test_id="T2", verification_id="V2", feature_id="F2", file_path=str(script))
    failure = schemas.TestResult(test_id="T2", file_path=str(script), status=schemas.TestStatus.FAILED,
                                 error_message=ERROR)
    prompts = []

    def make(answer, **kw):
        def llm(system, prompt, model):
            prompts.append(prompt)
            if isinstance(answer, Exception):
                raise answer
            return model.model_validate(answer)
        return R.Repairer(llm_json=llm, generated_dir=tmp_path / "gen", repairs_dir=tmp_path / "rep",
                          snapshot_provider=kw.pop("snapshot_provider", lambda: exploration),
                          history=kw.pop("history", None), use_rag=kw.pop("use_rag", False), **kw)
    return make, test, failure, prompts, tmp_path


def test_successful_repair(env):
    make, test, failure, prompts, tmp = env
    agent = make(FIX)
    repaired, = agent.repair([failure], {"T2": test})

    assert repaired.attempt == 1 and repaired.test_id == "T2" and repaired.file_path.endswith("T2.r1.spec.ts")
    code = open(repaired.file_path, encoding="utf-8").read()
    assert "name: 'Save', exact: true" in code and "Submit" not in code
    assert R.assertions_preserved(SCRIPT, code)
    assert 'name: \'Save\'' in prompts[0] or "Save" in prompts[0]          # snapshot de l'interface fourni
    assert "waiting for getByRole('button', { name: 'Submit' })" in prompts[0]

    trace = json.loads((tmp / "rep" / "T2.r1.json").read_text(encoding="utf-8"))
    assert trace["applied"] and trace["diagnosis"]["current_ui_checked"]
    assert trace["proposal"]["changes"][0]["new"].startswith("getByRole('button', { name: 'Save'")


def test_original_script_is_never_modified(env):
    make, test, failure, *_ = env
    make(FIX).repair([failure], {"T2": test})
    assert open(test.file_path, encoding="utf-8").read() == SCRIPT


def test_weakening_repair_is_refused_but_attempt_still_counts(env):
    make, test, failure, *_ = env
    bad = {"category": "locator_obsolete", "analysis": "x", "changes": [
        {"old": "await expect(page.locator('input[name=\"firstName\"]')).toHaveValue(firstName);",
         "new": "await expect(page).toBeTruthy();"}]}
    agent = make(bad)
    repaired, = agent.repair([failure], {"T2": test})
    assert repaired.attempt == 1                                            # la boucle reste bornée
    assert open(repaired.file_path, encoding="utf-8").read() == SCRIPT      # script inchangé
    outcome = agent.outcomes[("T2", 1)]
    assert not outcome.applied and "refusée" in " ".join(outcome.rejected)


def test_llm_failure_does_not_crash(env):
    make, test, failure, *_ = env
    agent = make(LLMError("hors service"))
    repaired, = agent.repair([failure], {"T2": test})
    assert repaired.attempt == 1 and "indisponible" in agent.outcomes[("T2", 1)].diagnosis.analysis


def test_unavailable_ui_snapshot_is_tolerated(env):
    make, test, failure, prompts, _ = env

    def boom():
        raise RuntimeError("OrangeHRM éteint")

    agent = make(FIX, snapshot_provider=boom)
    agent.repair([failure], {"T2": test})
    assert "(unavailable)" in prompts[0]
    assert not agent.outcomes[("T2", 1)].diagnosis.current_ui_checked


def test_no_failure_means_no_work(env):
    make, *_ = env
    assert make(FIX).repair([], {}) == []


def test_missing_script_raises(env):
    make, test, failure, *_ = env
    with pytest.raises(R.RepairError):
        make(FIX).repair([failure], {"T2": test.model_copy(update={"file_path": "nulle/part.spec.ts"})})


# ---------- historique (RAG) ----------
@pytest.fixture
def history(tmp_path, fake_embedding):
    from rag.store import get_client

    return RepairHistory(tmp_path / "h.db", chroma_client=get_client(tmp_path / "chroma"),
                         embedding_function=fake_embedding)


def test_past_repairs_are_injected_in_the_prompt(env, history):
    make, test, failure, prompts, _ = env
    history.add(schemas.RepairRecord(
        test_id="T9", failure_category=schemas.FailureCategory.LOCATOR_OBSOLETE, success=True,
        error_message="waiting for getByRole('button', { name: 'Submit' })", diagnosis="renommé",
        changes=[schemas.LocatorChange(old="Submit", new="Save")]))
    agent = make(FIX, history=history, use_rag=True)
    repaired, = agent.repair([failure], {"T2": test})
    assert "[1] Similar past repair (succeeded" in prompts[0] and repaired.rag_used


def test_rag_disabled_means_no_history_lookup(env, history):
    make, test, failure, prompts, _ = env
    history.add(schemas.RepairRecord(
        test_id="T9", failure_category=schemas.FailureCategory.LOCATOR_OBSOLETE, success=True,
        error_message="waiting for Submit", diagnosis="d", changes=[]))
    agent = make(FIX, history=history, use_rag=False)
    repaired, = agent.repair([failure], {"T2": test})
    assert "[1] Similar past repair" not in prompts[0] and not repaired.rag_used


def test_after_execute_records_the_verdict_once(env, history):
    make, test, failure, *_ = env
    agent = make(FIX, history=history)
    repaired, = agent.repair([failure], {"T2": test})
    result = schemas.TestResult(test_id="T2", file_path=repaired.file_path, attempt=1,
                                status=schemas.TestStatus.PASSED)
    agent.after_execute([result])
    agent.after_execute([result])                                  # deuxième appel : rien de plus
    (_, rec), = history.all_records()
    assert rec.success and rec.test_id == "T2" and rec.changes[0].new.endswith("exact: true })")


def test_failed_rerun_is_recorded_as_failure(env, history):
    make, test, failure, *_ = env
    agent = make(FIX, history=history)
    agent.repair([failure], {"T2": test})
    agent.after_execute([schemas.TestResult(test_id="T2", file_path="x", attempt=1,
                                            status=schemas.TestStatus.FAILED)])
    assert not history.all_records()[0][1].success


def test_initial_run_results_are_ignored(env, history):
    make, *_ = env
    agent = make(FIX, history=history)
    agent.after_execute([schemas.TestResult(test_id="T2", file_path="x", attempt=0,
                                            status=schemas.TestStatus.FAILED)])
    assert history.all_records() == []
