import io
import json
import sys
from pathlib import Path

from moohopper.cli import main, serve

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_run_with_external_evaluator(tmp_path, capsys):
    output = tmp_path / "result.json"
    code = main(
        [
            "run",
            str(EXAMPLES / "problem.json"),
            "--evaluator",
            f'"{sys.executable}" "{EXAMPLES / "evaluate.py"}"',
            "--population-size", "12",
            "--generations", "5",
            "-o", str(output),
        ]
    )
    assert code == 0
    result = json.loads(output.read_text())
    assert result["settings"]["population_size"] == 12  # flag overrides the file
    assert result["settings"]["seed"] == 1  # taken from the file
    assert result["evaluations"] == 60
    assert result["done"]
    assert result["pareto_front"]
    assert "generation 5/5" in capsys.readouterr().err


def test_run_reports_a_failing_evaluator(capsys):
    code = main(
        [
            "run",
            str(EXAMPLES / "problem.json"),
            "--evaluator",
            f'"{sys.executable}" -c "import sys; sys.exit(3)"',
        ]
    )
    assert code == 1
    assert "exited with code 3" in capsys.readouterr().err


def test_serve_session():
    problem = {
        "variables": [{"name": "x", "lower": 0, "upper": 1}],
        "objectives": [{"name": "a"}, {"name": "b"}],
    }

    def exchange(lines):
        out = io.StringIO()
        serve(io.StringIO("".join(json.dumps(line) + "\n" for line in lines)), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    # errors keep the server alive
    replies = exchange([{"op": "ask"}, {"op": "bogus"}, {"op": "stop"}, {"op": "ask"}])
    assert [r["ok"] for r in replies] == [False, False, True]

    # a full session, driven one request at a time the way a front end would
    settings = {"population_size": 4, "generations": 2, "seed": 1}
    requests = [{"op": "start", "problem": problem, "settings": settings}, {"op": "ask"}]
    for _ in range(2):
        candidates = exchange(requests)[-1]["candidates"]
        results = [
            {"id": c["id"], "objectives": {"a": c["variables"]["x"], "b": 1 - c["variables"]["x"]}}
            for c in candidates
        ]
        requests += [{"op": "tell", "results": results}, {"op": "ask"}]
    replies = exchange(requests[:-1] + [{"op": "result"}, {"op": "stop"}])
    assert all(r["ok"] for r in replies)
    assert replies[-3]["done"] is True
    assert replies[-2]["evaluations"] == 8
    assert replies[-2]["pareto_front"]
