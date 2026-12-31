import pytest

from moohopper import OptimizationSession, ProblemSpec, SessionError, Settings, SpecError

PROBLEM = {
    "variables": [{"name": "x", "lower": 0, "upper": 1}, {"name": "y", "lower": 0, "upper": 1}],
    "objectives": [{"name": "cost"}, {"name": "gain", "direction": "maximize"}],
    "constraints": [{"name": "limit"}],
}


def evaluate(candidates):
    return [
        {
            "id": c["id"],
            "objectives": {
                "cost": c["variables"]["x"] + c["variables"]["y"],
                "gain": c["variables"]["x"],
            },
            "constraints": {"limit": 0.2 - c["variables"]["x"]},
        }
        for c in candidates
    ]


def run(algorithm="nsga2"):
    session = OptimizationSession(
        ProblemSpec.from_dict(PROBLEM),
        Settings(algorithm=algorithm, population_size=12, generations=30, seed=1),
    )
    while not session.done:
        session.tell(evaluate(session.ask()))
    return session


@pytest.mark.parametrize("algorithm", ["nsga2", "nsga3"])
def test_finds_the_trade_off(algorithm):
    session = run(algorithm)
    front = session.pareto_front()
    assert session.generation == 30
    assert front
    for solution in front:
        assert solution["feasible"]
        assert solution["variables"]["x"] >= 0.2
        # cost is minimized, so y is driven to 0 and cost approaches x
        assert solution["variables"]["y"] < 0.1
        # gain is reported as given, not negated
        assert solution["objectives"]["gain"] == pytest.approx(solution["variables"]["x"])


def test_same_seed_gives_same_result():
    assert run().pareto_front() == run().pareto_front()


def test_ask_twice_is_an_error():
    session = OptimizationSession(ProblemSpec.from_dict(PROBLEM), Settings(population_size=4))
    session.ask()
    with pytest.raises(SessionError, match="not been told"):
        session.ask()


def test_tell_rejects_incomplete_and_bad_results():
    session = OptimizationSession(ProblemSpec.from_dict(PROBLEM), Settings(population_size=4))
    with pytest.raises(SessionError, match="call ask first"):
        session.tell([])
    results = evaluate(session.ask())
    with pytest.raises(SessionError, match="missing results"):
        session.tell(results[:-1])
    broken = [dict(r) for r in results]
    broken[0]["objectives"] = {"cost": float("nan"), "gain": 1.0}
    with pytest.raises(SessionError, match="finite number"):
        session.tell(broken)
    session.tell(results)  # the session is still usable after a rejected tell
    assert session.generation == 1


def test_invalid_definitions_are_rejected():
    with pytest.raises(SpecError, match="lower"):
        ProblemSpec.from_dict({**PROBLEM, "variables": [{"name": "x", "lower": 1, "upper": 1}]})
    with pytest.raises(SpecError, match="duplicate"):
        ProblemSpec.from_dict({**PROBLEM, "objectives": [{"name": "a"}, {"name": "a"}]})
    with pytest.raises(SpecError, match="direction"):
        ProblemSpec.from_dict({**PROBLEM, "objectives": [{"name": "a", "direction": "up"}]})
    with pytest.raises(SpecError, match="unknown algorithm"):
        OptimizationSession(ProblemSpec.from_dict(PROBLEM), Settings(algorithm="nope"))
