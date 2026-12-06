import json
import subprocess

import pytest

import schemas
from agents import executor as E

TEST = schemas.GeneratedTest(test_id="T1", verification_id="V1", feature_id="F1", file_path="generated_tests/T1.spec.ts")


def report(status="passed", message=None, attachments=None, duration=1200, nested=False, more=()):
    result = {"status": status, "duration": duration, "attachments": attachments or []}
    if message:
        result["error"] = {"message": message}
        result["errors"] = [{"message": message}] + [{"message": m} for m in more]
    spec = {"title": "x", "tests": [{"results": [result]}]}
    suite = {"title": "T1.spec.ts", "specs": [spec], "suites": []}
    return {"suites": [{"title": "root", "specs": [], "suites": [suite]}] if nested else [suite], "errors": []}


def test_passed():
    r = E.parse_report(report(), TEST)
    assert r.status == schemas.TestStatus.PASSED and r.duration_ms == 1200 and r.error_message is None
    assert (r.test_id, r.attempt) == ("T1", 0)


def test_assertion_failure_is_failed_and_ansi_is_stripped():
    msg = "\x1b[31mError: expect(locator).toBeVisible() failed\x1b[39m\n\nLocator: getByText('x')"
    r = E.parse_report(report("failed", msg), TEST)
    assert r.status == schemas.TestStatus.FAILED and "\x1b" not in r.error_message


def test_locator_timeout_is_error_not_failed():
    r = E.parse_report(report("failed", "locator.click: Test timeout of 30000ms exceeded."), TEST)
    assert r.status == schemas.TestStatus.ERROR
    assert E.parse_report(report("timedOut", "Test timeout"), TEST).status == schemas.TestStatus.ERROR


def test_locator_details_hidden_in_second_error_are_kept_and_do_not_trigger_failed():
    detail = ("Error: locator.click: Test timeout of 6000ms exceeded.\nCall log:\n  - waiting for "
              "getByRole('button', { name: 'Absent' })\n\n> 4 | await page.getByRole(...).click();\n"
              "  5 | await expect(page).toHaveURL(/x/);")
    r = E.parse_report(report("failed", "Test timeout of 6000ms exceeded.", more=[detail]), TEST)
    assert "waiting for getByRole('button', { name: 'Absent' })" in r.error_message
    assert r.status == schemas.TestStatus.ERROR            # l'expect(...) du code affiché ne compte pas


def test_skipped_test_is_an_error_because_it_verifies_nothing():
    r = E.parse_report(report("skipped"), TEST)
    assert r.status == schemas.TestStatus.ERROR and "ignoré" in r.error_message


def test_nested_suites_and_attachments():
    att = [{"name": "screenshot", "path": "/tmp/s.png"}, {"name": "trace", "path": "/tmp/t.zip"}, {"name": "other"}]
    r = E.parse_report(report("failed", "expect(x) failed", att, nested=True), TEST)
    assert r.screenshot_path == "/tmp/s.png" and r.trace_path == "/tmp/t.zip"


def test_global_error_and_empty_report():
    r = E.parse_report({"suites": [], "errors": [{"message": "SyntaxError: Unexpected token"}]}, TEST)
    assert r.status == schemas.TestStatus.ERROR and "SyntaxError" in r.error_message
    assert E.parse_report({"suites": [], "errors": []}, TEST).status == schemas.TestStatus.ERROR


# ---------- exécuteur avec faux lanceur ----------
def fake_runner(payload, returncode=0, stderr=""):
    calls = []

    def run(cmd, env, cwd, timeout):
        calls.append((cmd, env, cwd, timeout))
        return subprocess.CompletedProcess(cmd, returncode, stdout=payload, stderr=stderr)
    run.calls = calls
    return run


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "T1.r2.spec.ts"
    path.write_text("// test", encoding="utf-8")
    return schemas.GeneratedTest(test_id="T1", verification_id="V1", feature_id="F1", file_path=str(path), attempt=2)


def test_executor_builds_the_command_and_environment(spec, tmp_path):
    run = fake_runner(json.dumps(report()))
    (r,) = E.Executor(e2e_dir=tmp_path / "e2e", output_dir=tmp_path / "out", runner=run).execute([spec])
    cmd, env, cwd, timeout = run.calls[0]
    assert r.status == schemas.TestStatus.PASSED and r.attempt == 2
    assert r"T1\.r2\.spec\.ts" in cmd and "--reporter=json" in cmd and "playwright" in cmd
    assert env["PW_TEST_DIR"] == str(tmp_path) and str(tmp_path / "e2e" / "node_modules") in env["NODE_PATH"]
    assert env["ORANGEHRM_URL"] and cwd == tmp_path / "e2e" and timeout > 0


def test_scripts_run_independently(spec, tmp_path):
    other = tmp_path / "T2.spec.ts"
    other.write_text("// x", encoding="utf-8")
    t2 = spec.model_copy(update={"test_id": "T2", "file_path": str(other), "attempt": 0})
    run = fake_runner(json.dumps(report()))
    results = E.Executor(runner=run).execute([spec, t2])
    assert [r.test_id for r in results] == ["T1", "T2"] and len(run.calls) == 2


def test_missing_script(tmp_path):
    t = schemas.GeneratedTest(test_id="T9", verification_id="V", feature_id="F", file_path=str(tmp_path / "nope.spec.ts"))
    (r,) = E.Executor(runner=fake_runner("{}")).execute([t])
    assert r.status == schemas.TestStatus.ERROR and "introuvable" in r.error_message


def test_unreadable_report_gives_a_clear_error(spec):
    (r,) = E.Executor(runner=fake_runner("pas du json", 1, "browserType.launch: Executable doesn't exist")).execute([spec])
    assert r.status == schemas.TestStatus.ERROR and "Executable doesn't exist" in r.error_message


def test_timeout_does_not_crash_the_pipeline(spec):
    def slow(cmd, env, cwd, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    (r,) = E.Executor(runner=slow, timeout_s=5).execute([spec])
    assert r.status == schemas.TestStatus.ERROR and "délai dépassé" in r.error_message