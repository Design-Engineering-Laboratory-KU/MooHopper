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


def run_with_failures(fails):
    session = OptimizationSession(
        ProblemSpec.from_dict(PROBLEM), Settings(population_size=12, generations=30, seed=1)
    )
    while not session.done:
        results = evaluate(session.ask())
        session.tell(
            [{"id": r["id"], "failed": True} if fails(r) else r for r in results]
        )
    return session


def test_failed_candidates_are_avoided_and_the_search_goes_on():
    # every design with cost above 0.6 cannot be evaluated
    session = run_with_failures(lambda result: result["objectives"]["cost"] > 0.6)
    front = session.pareto_front()
    assert session.generation == 30
    assert 0 < session.failures < session.evaluations
    assert session.summary()["failures"] == session.failures
    assert len(front) > 3
    for solution in front:
        assert solution["feasible"]
        assert solution["objectives"]["cost"] <= 0.6
        assert set(solution["constraints"]) == {"limit"}  # the hidden constraint is not shown


def test_when_everything_fails_the_front_is_empty():
    session = run_with_failures(lambda result: True)
    assert session.failures == session.evaluations == 360
    assert session.pareto_front() == []


def test_failed_candidates_rank_below_infeasible_ones():
    # nothing is feasible (limit is violated everywhere); half of the designs also fail
    session = OptimizationSession(
        ProblemSpec.from_dict(PROBLEM), Settings(population_size=12, generations=10, seed=1)
    )
    while not session.done:
        candidates = session.ask()
        session.tell(
            [
                {"id": c["id"], "failed": True}
                if c["variables"]["y"] > 0.5
                else {
                    "id": c["id"],
                    "objectives": {"cost": 1.0, "gain": 1.0},
                    "constraints": {"limit": 5.0 + c["variables"]["y"]},
                }
                for c in candidates
            ]
        )
    front = session.pareto_front()
    assert front  # the least infeasible evaluated design, never a failed one
    assert all(not s["feasible"] and s["variables"]["y"] <= 0.5 for s in front)


MIXED = {
    "variables": [
        {"name": "count", "lower": 2, "upper": 9, "type": "integer"},
        {"name": "size", "lower": 0, "upper": 1},
    ],
    "objectives": [{"name": "cost"}, {"name": "gain", "direction": "maximize"}],
}


def evaluate_mixed(candidates):
    return [
        {
            "id": c["id"],
            "objectives": {
                "cost": c["variables"]["count"] + c["variables"]["size"],
                "gain": c["variables"]["count"],
            },
        }
        for c in candidates
    ]


@pytest.mark.parametrize("algorithm", ["nsga2", "nsga3"])
def test_integer_variables_only_take_whole_values(algorithm):
    session = OptimizationSession(
        ProblemSpec.from_dict(MIXED),
        Settings(algorithm=algorithm, population_size=16, generations=25, seed=1),
    )
    counts = set()
    while not session.done:
        candidates = session.ask()
        for c in candidates:
            assert type(c["variables"]["count"]) is int
            assert 2 <= c["variables"]["count"] <= 9
            assert type(c["variables"]["size"]) is float
            counts.add(c["variables"]["count"])
        session.tell(evaluate_mixed(candidates))
    assert counts == set(range(2, 10))  # every value is tried, the bounds included
    front = session.pareto_front()
    assert {s["variables"]["count"] for s in front} >= {2, 9}
    assert all(type(s["variables"]["count"]) is int and s["variables"]["size"] < 0.1 for s in front)
    assert not session.exhausted


def test_a_small_integer_space_ends_early_once_everything_is_tried():
    problem = ProblemSpec.from_dict(
        {
            "variables": [
                {"name": "a", "lower": 0, "upper": 2, "type": "integer"},
                {"name": "b", "lower": 0, "upper": 1, "type": "integer"},
            ],
            "objectives": [{"name": "f"}, {"name": "g"}],
        }
    )
    session = OptimizationSession(problem, Settings(population_size=10, generations=50, seed=1))
    tried = []
    while not session.done:
        candidates = session.ask()
        tried += [(c["variables"]["a"], c["variables"]["b"]) for c in candidates]
        session.tell(
            [
                {"id": c["id"], "objectives": {"f": c["variables"]["a"], "g": -c["variables"]["a"] + c["variables"]["b"]}}
                for c in candidates
            ]
        )
    assert sorted(tried) == [(a, b) for a in range(3) for b in range(2)]  # all 6, each once
    assert session.exhausted and session.summary()["exhausted"]
    assert session.generation < 50
    assert sorted(s["variables"]["a"] for s in session.pareto_front()) == [0, 1, 2]


def test_integer_variables_need_whole_bounds():
    with pytest.raises(SpecError, match="whole-number"):
        ProblemSpec.from_dict(
            {**MIXED, "variables": [{"name": "n", "lower": 0.5, "upper": 3, "type": "integer"}]}
        )
    with pytest.raises(SpecError, match="type must be"):
        ProblemSpec.from_dict(
            {**MIXED, "variables": [{"name": "n", "lower": 0, "upper": 3, "type": "bool"}]}
        )


def test_stepped_variables_stay_on_their_grid():
    problem = ProblemSpec.from_dict(
        {
            "variables": [
                {"name": "even", "lower": 2, "upper": 9, "type": "integer", "step": 2},
                {"name": "coarse", "lower": 0, "upper": 1, "step": 0.1},
                {"name": "free", "lower": 0, "upper": 1},
            ],
            "objectives": [{"name": "f"}, {"name": "g"}],
        }
    )
    session = OptimizationSession(problem, Settings(population_size=20, generations=20, seed=1))
    grid = [round(0.1 * k, 12) for k in range(11)]
    seen = set()
    while not session.done:
        candidates = session.ask()
        for c in candidates:
            v = c["variables"]
            assert type(v["even"]) is int and v["even"] in (2, 4, 6, 8)  # 9 is off the grid
            assert v["coarse"] in grid  # exactly 0.3, not 0.30000000000000004
            seen.add(tuple(v.values()))
        batch = [tuple(c["variables"].values()) for c in candidates]
        assert len(batch) == len(set(batch))  # no design twice in one generation
        session.tell(
            [
                {
                    "id": c["id"],
                    "objectives": {
                        "f": c["variables"]["even"] + c["variables"]["coarse"],
                        "g": -c["variables"]["even"] + c["variables"]["free"],
                    },
                }
                for c in candidates
            ]
        )
    assert {c[0] for c in seen} == {2, 4, 6, 8}
    assert {c[1] for c in seen} == set(grid)
    front = [tuple(s["variables"].values()) for s in session.pareto_front()]
    assert len(front) == len(set(front))


def test_invalid_steps_are_rejected():
    def variable(**fields):
        return {**MIXED, "variables": [{"name": "v", "lower": 0, "upper": 4, **fields}]}

    for fields in ({"step": 0}, {"step": -1}, {"step": 5}):
        with pytest.raises(SpecError, match="step must be"):
            ProblemSpec.from_dict(variable(**fields))
    with pytest.raises(SpecError, match="whole-number step"):
        ProblemSpec.from_dict(variable(type="integer", step=0.5))


def small_grid_session(tmp_path=None, generations=30):
    problem = ProblemSpec.from_dict(
        {
            "variables": [
                {"name": "a", "lower": 0, "upper": 5, "type": "integer"},
                {"name": "b", "lower": 0, "upper": 5, "type": "integer"},
            ],
            "objectives": [{"name": "f"}, {"name": "g", "direction": "maximize"}],
            "constraints": [{"name": "limit"}],
        }
    )
    return OptimizationSession(
        problem,
        Settings(population_size=8, generations=generations, seed=1),
        history_file=None if tmp_path is None else tmp_path / "history.jsonl",
    )


def evaluate_grid(candidates):
    return [
        {"id": c["id"], "failed": True}
        if c["variables"]["a"] == 5
        else {
            "id": c["id"],
            "objectives": {"f": c["variables"]["a"] + c["variables"]["b"], "g": c["variables"]["a"]},
            "constraints": {"limit": 1 - c["variables"]["a"]},
        }
        for c in candidates
    ]


def test_no_design_is_evaluated_twice_and_everything_is_in_the_history():
    session = small_grid_session()
    asked = []
    while not session.done:
        candidates = session.ask()
        assert candidates  # the front end is never asked to evaluate nothing
        asked += [(c["variables"]["a"], c["variables"]["b"]) for c in candidates]
        session.tell(evaluate_grid(candidates))

    assert len(asked) == len(set(asked))  # 36 designs exist; none was asked for twice
    assert session.reused > 0  # the search did propose old designs again
    assert session.evaluations == len(asked) == len(session.history)
    assert session.summary()["reused"] == session.reused

    assert [r["id"] for r in session.history] == list(range(len(asked)))
    assert [(r["variables"]["a"], r["variables"]["b"]) for r in session.history] == asked
    generations = [r["generation"] for r in session.history]
    assert generations == sorted(generations) and generations[0] == 1
    for record in session.history:
        a, b = record["variables"]["a"], record["variables"]["b"]
        if a == 5:
            assert record["failed"] and "objectives" not in record
        else:
            assert record["objectives"] == {"f": a + b, "g": a}  # as given, not negated
            assert record["constraints"] == {"limit": 1 - a}
            assert record["feasible"] == (a >= 1)
    assert session.failures == sum(r["failed"] for r in session.history)


def test_reusing_results_does_not_change_the_outcome():
    # the same run, once with every proposal evaluated by hand from the cache-free formula
    session = small_grid_session()
    while not session.done:
        session.tell(evaluate_grid(session.ask()))
    front = sorted((s["variables"]["a"], s["variables"]["b"]) for s in session.pareto_front())
    assert front == [(1, 0), (2, 0), (3, 0), (4, 0)]  # b is driven to 0; a = 0 is infeasible, 5 fails


def test_history_file_is_written_as_the_run_goes(tmp_path):
    import json

    session = small_grid_session(tmp_path, generations=3)
    path = tmp_path / "history.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(lines) == 1 and lines[0]["type"] == "start"
    assert lines[0]["problem"] == json.loads(json.dumps(session.problem.to_dict()))
    assert lines[0]["settings"]["population_size"] == 8

    first = session.ask()
    session.tell(evaluate_grid(first))
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines[1:] == session.history  # already on disk mid-run
    assert [line["id"] for line in lines[1:]] == [c["id"] for c in first]

    while not session.done:
        session.tell(evaluate_grid(session.ask()))
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert lines[1:] == session.history


def test_a_rejected_tell_records_nothing(tmp_path):
    session = small_grid_session(tmp_path)
    results = evaluate_grid(session.ask())
    with pytest.raises(SessionError):
        session.tell(results[:-1])
    assert session.history == [] and session.evaluations == 0
    assert len((tmp_path / "history.jsonl").read_text().splitlines()) == 1


def test_an_unwritable_history_file_is_an_error(tmp_path):
    with pytest.raises(SessionError, match="history file"):
        OptimizationSession(
            ProblemSpec.from_dict(PROBLEM), history_file=tmp_path / "no-such-folder" / "h.jsonl"
        )
