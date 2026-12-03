import pytest

pytest.importorskip("langgraph")

import schemas
from orchestrator import graph as g
from orchestrator.fakes import make_fake_agents


def run(**fake):
    request = schemas.TestRequest(base_url="http://x")
    return g.run_pipeline(make_fake_agents(**fake), request)


def count(state, node):
    return state.trace.count(node)


def test_happy_path_goes_straight_to_evaluation(request_obj):
    state = run()
    assert state.trace == ["explore", "analyze", "generate", "validate", "execute", "evaluate"]
    assert state.repair_attempts == {} and state.metrics.success_rate.value == 1.0
    assert state.metrics.coverage.value == 1.0


def test_rejected_script_is_regenerated_once():
    state = run(invalid_first={"T1"})
    assert state.trace[:5] == ["explore", "analyze", "generate", "validate", "generate"]
    assert state.regen_attempts == {"T1": 1}
    assert state.metrics.valid_rate.value == 1.0 and state.metrics.success_rate.value == 1.0


def test_failed_test_is_repaired_revalidated_and_rerun():
    state = run(fail_first={"T2"})
    assert state.trace == ["explore", "analyze", "generate", "validate", "execute",
                           "repair", "validate", "execute", "evaluate"]
    assert state.repair_attempts == {"T2": 1}
    assert {t.test_id: t.attempt for t in state.generated}["T2"] == 1
    assert state.metrics.success_rate.value == 1.0
    assert state.metrics.repair_rate.value == 1.0           # 1 test à réparer, 1 réparé
    assert count(state, "repair") == 1 and count(state, "execute") == 2


def test_repair_is_bounded_by_the_limit():
    state = run(never_fixable={"T3"})
    assert state.repair_attempts == {"T3": 2}                # MAX_REPAIR_ATTEMPTS par défaut
    assert count(state, "repair") == 2 and state.trace[-1] == "evaluate"
    assert state.metrics.repair_rate.value == 0.0
    assert state.metrics.success_rate.numerator == 3 and state.metrics.success_rate.denominator == 4


def test_repair_limit_is_configurable():
    request = schemas.TestRequest(base_url="http://x")
    state = g.run_pipeline(make_fake_agents(never_fixable={"T1"}), request, max_repair=1)
    assert state.repair_attempts == {"T1": 1}


def test_script_always_rejected_stops_at_regeneration_limit():
    state = run(always_invalid={"T4"})
    assert state.regen_attempts == {"T4": 2} and state.trace[-1] == "evaluate"
    assert state.metrics.valid_rate.numerator == 3
    assert state.metrics.coverage.numerator == 3             # la fonctionnalité de T4 n'est pas couverte


def test_invalid_scripts_are_never_executed():
    state = run(always_invalid={"T4"})
    assert "T4" not in {r.test_id for r in state.results}


def test_each_failed_test_repaired_independently():
    state = run(fail_first={"T1", "T2"}, never_fixable={"T4"})
    assert state.repair_attempts == {"T1": 1, "T2": 1, "T4": 2}


def test_routing_functions_are_pure(request_obj):
    state = g.GraphState(request=request_obj)
    assert g.route_after_validate(state, 2, 2) == "evaluate"   # rien à faire sur un état vide
    assert g.route_after_execute(state, 2) == "evaluate"
