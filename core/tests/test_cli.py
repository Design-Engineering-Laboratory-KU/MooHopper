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
            "--history", str(tmp_path / "history.jsonl"),
        ]
    )
    assert code == 0
    history = [json.loads(line) for line in (tmp_path / "history.jsonl").read_text().splitlines()]
    assert history[0]["type"] == "start"
    assert len(history) == 1 + 60 and all(line["type"] == "evaluation" for line in history[1:])
    result = json.loads(output.read_text())
    assert result["settings"]["population_size"] == 12  # flag overrides the file
    assert result["settings"]["seed"] == 1  # taken from the file
    assert result["evaluations"] == 60
    assert result["failures"] == 0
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
    replies = exchange(requests[:-1] + [{"op": "result"}, {"op": "history"}, {"op": "stop"}])
    assert all(r["ok"] for r in replies)
    assert replies[-4]["done"] is True and replies[-4]["reused"] == 0
    assert replies[-3]["evaluations"] == 8
    assert replies[-3]["pareto_front"]
    assert [e["id"] for e in replies[-2]["evaluations"]] == list(range(8))
    assert replies[-2]["evaluations"][0]["objectives"].keys() == {"a", "b"}


def test_version_comes_from_the_version_file():
    # One number for everything: the VERSION file at the repository root.
    # If this fails after editing VERSION, reinstall: pip install -e ".[dev]"
    import moohopper

    expected = (Path(__file__).parent.parent.parent / "VERSION").read_text().strip()
    assert moohopper.__version__ == expected


def test_doctor_reports_the_environment(capsys, tmp_path, monkeypatch):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "bundled: no" in out and "pymoo: " in out and "self-test: ok" in out
    assert sys.executable in out

    # a developer's environment is not the installer's
    assert main(["doctor", "--require-bundled"]) == 1
    assert "not the Python environment shipped" in capsys.readouterr().err

    # the installer's environment carries the marker file at its root
    (tmp_path / "MOOHOPPER_BUNDLED").write_text("")
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    assert main(["doctor", "--require-bundled"]) == 0
    assert "bundled: yes" in capsys.readouterr().out
