import json

import pytest

import schemas
from evaluator import compare as C
from evaluator.evaluator import Evaluator, format_report
from evaluator.metrics import compute, measure_stability
from orchestrator import graph as g
from orchestrator.fakes import make_fake_agents

S = schemas.TestStatus


def pipeline(tmp_path, runs=3, label="essai", **fake):
    """Lance le pipeline avec de faux agents et le VRAI évaluateur."""
    agents = make_fake_agents(**fake)
    evaluator = Evaluator(label=label, execute=agents.execute, out_dir=tmp_path / "out", generated_dir=tmp_path / "gen")
    agents.evaluate = evaluator.evaluate
    state = g.run_pipeline(agents, schemas.TestRequest(base_url="x", stability_runs=runs), label=label)
    return state, evaluator.last_report, evaluator


def fractions(report):
    m = report.metrics
    return {name: (getattr(m, name).numerator, getattr(m, name).denominator)
            for name in ("valid_rate", "success_rate", "repair_rate", "coverage")}


def test_everything_passes(tmp_path):
    _, report, _ = pipeline(tmp_path)
    assert fractions(report) == {"valid_rate": (4, 4), "success_rate": (4, 4), "repair_rate": (0, 0), "coverage": (4, 4)}
    assert report.metrics.repair_rate.value is None             # rien à réparer : n/a, pas 0 %
    assert report.metrics.stability == 1.0 and report.metrics.rag_enabled


def test_failed_test_repaired(tmp_path):
    _, report, _ = pipeline(tmp_path, fail_first={"T2"})
    assert fractions(report)["success_rate"] == (3, 4)          # T2 a échoué à la 1re exécution
    assert fractions(report)["repair_rate"] == (1, 1)
    assert (report.final_success.numerator, report.final_success.denominator) == (4, 4)
    assert report.repair_attempts == {"T2": 1}


def test_unfixable_test_counts_against_repair_rate(tmp_path):
    _, report, _ = pipeline(tmp_path, never_fixable={"T3"})
    assert fractions(report)["repair_rate"] == (0, 1) and report.repair_attempts == {"T3": 2}
    assert (report.final_success.numerator, report.final_success.denominator) == (3, 4)


def test_regeneration_lowers_valid_rate_but_not_coverage(tmp_path):
    _, report, _ = pipeline(tmp_path, invalid_first={"T1"})
    assert fractions(report)["valid_rate"] == (4, 5) and fractions(report)["coverage"] == (4, 4)
    assert report.regenerations == 1


def test_script_never_valid_lowers_coverage(tmp_path):
    _, report, _ = pipeline(tmp_path, always_invalid={"T4"})
    assert fractions(report)["valid_rate"] == (3, 6)            # 4 scripts + 2 régénérations, 3 valides
    assert fractions(report)["coverage"] == (3, 4)
    assert next(t for t in report.per_test if t["test_id"] == "T4")["final"] is None   # jamais exécuté


def test_state_metrics_come_from_the_evaluator(tmp_path):
    state, report, _ = pipeline(tmp_path, fail_first={"T1"})
    assert state.metrics == report.metrics


# ---------- stabilité ----------
def test_flaky_test_is_detected(tmp_path):
    flips = {"n": 0}
    agents = make_fake_agents()
    real = agents.execute

    def flaky(tests):
        out = real(tests)
        flips["n"] += 1
        return [r.model_copy(update={"status": S.FAILED if r.test_id == "T3" and flips["n"] % 2 == 0 else r.status})
                for r in out]

    ev = Evaluator(execute=flaky, out_dir=tmp_path / "out", generated_dir=tmp_path)
    agents.evaluate = ev.evaluate
    g.run_pipeline(agents, schemas.TestRequest(base_url="x", stability_runs=3))
    assert ev.last_report.metrics.stability == 0.75              # 3 tests stables sur 4
    assert next(t for t in ev.last_report.per_test if t["test_id"] == "T3")["stable"] is False


def test_no_reexecution_when_stability_runs_is_one(tmp_path):
    state, report, ev = pipeline(tmp_path, runs=1)
    assert report.metrics.stability is None and any("stabilité non mesurée" in n for n in report.notes)


def test_number_of_reexecutions(tmp_path):
    state, _, _ = pipeline(tmp_path, runs=1)
    calls = []
    agents = make_fake_agents()
    flags = measure_stability(state, lambda tests: calls.append(len(tests)) or agents.execute(tests), runs=4)
    assert calls == [4, 4, 4] and all(len(v) == 4 for v in flags.values())    # 1 exécution du pipeline + 3
    assert measure_stability(state, agents.execute, runs=1) is None


def test_stability_failure_does_not_lose_the_other_metrics(tmp_path):
    agents = make_fake_agents()

    def boom(tests):
        raise RuntimeError("Playwright indisponible")

    ev = Evaluator(execute=boom, out_dir=tmp_path / "out", generated_dir=tmp_path)
    agents.evaluate = ev.evaluate
    g.run_pipeline(agents, schemas.TestRequest(base_url="x", stability_runs=3))
    assert ev.last_report.metrics.stability is None and fractions(ev.last_report)["success_rate"] == (4, 4)
    assert any("Playwright indisponible" in n for n in ev.last_report.notes)


# ---------- vérification indépendante des assertions ----------
ORIGINAL = ("import { test, expect } from '@playwright/test';\ntest('x', async ({ page }) => {\n"
            "  await page.getByRole('button', { name: 'Submit' }).click();\n"
            "  await expect(page).toHaveURL(/done/);\n  await expect(page.locator('h1')).toHaveText('Saved');\n});\n")


def repaired_state(tmp_path, repaired_code):
    (tmp_path / "T1.spec.ts").write_text(ORIGINAL, encoding="utf-8")
    final = tmp_path / "T1.r1.spec.ts"
    final.write_text(repaired_code, encoding="utf-8")
    state = g.GraphState(request=schemas.TestRequest(base_url="x"))
    state.analysis = schemas.AnalysisResult(features=[schemas.Feature(id="F1", name="f")], verifications=[])
    state.generated = [schemas.GeneratedTest(test_id="T1", verification_id="V1", feature_id="F1",
                                             file_path=str(final), attempt=1)]
    state.validations = [schemas.ValidationReport(test_id="T1", file_path=str(final), valid=True)]   # l'Agent 4 a laissé passer
    state.results = [schemas.TestResult(test_id="T1", file_path="x", status=S.ERROR, attempt=0),
                     schemas.TestResult(test_id="T1", file_path="x", status=S.PASSED, attempt=1)]
    return state


def test_honest_repair_is_counted(tmp_path):
    report = compute(repaired_state(tmp_path, ORIGINAL.replace("'Submit'", "'Go'")), generated_dir=tmp_path)
    assert fractions(report)["repair_rate"] == (1, 1)


def test_weakened_repair_is_not_counted_even_if_the_validator_missed_it(tmp_path):
    weak = ORIGINAL.replace("toHaveText('Saved')", "toBeVisible()")
    report = compute(repaired_state(tmp_path, weak), generated_dir=tmp_path)
    assert fractions(report)["repair_rate"] == (0, 1)             # le test passe, mais il vérifie moins
    assert (report.final_success.numerator, report.final_success.denominator) == (1, 1)


def test_empty_state_has_no_invented_values():
    report = compute(g.GraphState(request=schemas.TestRequest(base_url="x")))
    m = report.metrics
    assert m.valid_rate.value is None and m.success_rate.value is None and m.coverage.value is None
    text = format_report(report)
    assert "n/a" in text and "0%" not in text                    # jamais « 0 % » quand il n'y a rien à mesurer


# ---------- fichiers produits ----------
def test_files_are_written(tmp_path):
    _, report, ev = pipeline(tmp_path, label="avec-rag")
    out = tmp_path / "out"
    assert schemas.load_json(schemas.Metrics, out / "metrics.json") == report.metrics
    assert json.loads((out / "evaluation_report.json").read_text(encoding="utf-8"))["label"] == "avec-rag"
    (run,) = list((out / "runs").glob("avec-rag_*.json"))
    assert json.loads(run.read_text(encoding="utf-8"))["metrics"]["coverage"]["denominator"] == 4


def test_report_is_readable(tmp_path):
    _, report, _ = pipeline(tmp_path, fail_first={"T2"})
    text = format_report(report)
    assert "Réparation validée" in text and "(1/1)" in text and "T2" in text


# ---------- comparaison ----------
def fake_run(label, rag, valid, success, stability=None, repair=None):
    mv = lambda v: {"numerator": 0, "denominator": 0, "value": v}
    return {"label": label, "metrics": {"valid_rate": mv(valid), "success_rate": mv(success), "repair_rate": mv(repair),
                                        "stability": stability, "coverage": mv(1.0), "rag_enabled": rag}}


def test_aggregate_mean_and_standard_deviation():
    runs = [fake_run("avec", True, 0.8, 0.6), fake_run("avec", True, 1.0, 0.8), fake_run("sans", False, 0.5, 0.4)]
    agg = C.aggregate(runs)
    assert agg["avec"]["n"] == 2 and agg["avec"]["valid_rate"][0] == pytest.approx(0.9)
    assert agg["avec"]["valid_rate"][1] == pytest.approx(0.1414, abs=1e-3)
    assert agg["sans"]["success_rate"][1] == 0.0                  # un seul lancement : écart-type 0, signalé à part


def test_none_values_are_skipped_not_counted_as_zero():
    runs = [fake_run("a", True, 0.5, 0.5, repair=None), fake_run("a", True, 0.5, 0.5, repair=1.0)]
    agg = C.aggregate(runs)
    assert agg["a"]["repair_rate"][0] == 1.0 and agg["a"]["repair_rate"][2] == 1
    assert agg["a"]["stability"] is None


def test_group_by_rag_ignores_labels():
    runs = [fake_run("x", True, 1, 1), fake_run("y", True, 1, 1), fake_run("z", False, 1, 1)]
    assert {k: v["n"] for k, v in C.aggregate(runs, by="rag").items()} == {"avec RAG": 2, "sans RAG": 1}


def test_tables(tmp_path):
    agg = C.aggregate([fake_run("avec", True, 0.8, 0.6), fake_run("avec", True, 1.0, 0.8), fake_run("sans", False, 0.5, 0.4)])
    text, md = C.format_table(agg), C.format_table(agg, markdown=True)
    assert "avec (n=2)" in text and "90% ± 14" in text and "n/a" in text
    assert md.startswith("| Métrique | avec (n=2) | sans (n=1) |") and "|---|---|---|" in md


def test_load_runs_reads_the_files_the_evaluator_writes(tmp_path):
    pipeline(tmp_path, label="avec-rag")
    pipeline(tmp_path, label="sans-rag", fail_first={"T1"})
    agg = C.aggregate(C.load_runs(tmp_path / "out" / "runs"))
    assert set(agg) == {"avec-rag", "sans-rag"}
    assert agg["avec-rag"]["success_rate"][0] == 1.0 and agg["sans-rag"]["success_rate"][0] == 0.75
