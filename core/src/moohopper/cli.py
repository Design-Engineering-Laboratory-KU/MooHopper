"""Command line interface.

    moohopper run PROBLEM.json --evaluator "CMD"   optimize, evaluating with an external program
    moohopper serve                                ask/tell over stdin/stdout for front ends
    moohopper algorithms                           list the available algorithms
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from typing import Any, TextIO

from moohopper.problem import ProblemSpec, Settings, SpecError, load_problem_file
from moohopper.session import OptimizationSession, SessionError


def build_parser() -> argparse.ArgumentParser:
    from moohopper import __version__

    parser = argparse.ArgumentParser(prog="moohopper", description="Multi-objective optimization.")
    parser.add_argument("--version", action="version", version=f"moohopper {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser(
        "run",
        help="optimize a problem, evaluating candidates with an external program",
        description=(
            "Once per generation the evaluator is started and given "
            '{"candidates": [{"id", "variables"}]} as JSON on stdin. It must print '
            '{"results": [{"id", "objectives", "constraints"}]} as JSON on stdout.'
        ),
    )
    run.add_argument("problem", help="problem definition file (JSON)")
    run.add_argument("--evaluator", required=True, metavar="CMD", help="command that evaluates candidates")
    run.add_argument("--algorithm", help="algorithm name (see 'moohopper algorithms')")
    run.add_argument("--population-size", type=int, metavar="N")
    run.add_argument("--generations", type=int, metavar="N")
    run.add_argument("--seed", type=int)
    run.add_argument("-o", "--output", metavar="FILE", help="write the result here instead of stdout")
    run.add_argument("-q", "--quiet", action="store_true", help="do not report progress on stderr")
    run.set_defaults(handler=_run)

    serve = commands.add_parser(
        "serve",
        help="run an ask/tell session over stdin/stdout (JSON Lines), for front ends",
    )
    serve.set_defaults(handler=_serve)

    algorithms = commands.add_parser("algorithms", help="list the available algorithms")
    algorithms.set_defaults(handler=_algorithms)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (SpecError, SessionError, EvaluatorError) as error:
        print(f"moohopper: error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# --- run -------------------------------------------------------------------


class EvaluatorError(RuntimeError):
    """The external evaluator failed or answered with something unusable."""


def _run(args: argparse.Namespace) -> int:
    problem, file_settings = load_problem_file(args.problem)
    overrides = {
        "algorithm": args.algorithm,
        "population_size": args.population_size,
        "generations": args.generations,
        "seed": args.seed,
    }
    settings = Settings.from_dict(
        file_settings | {key: value for key, value in overrides.items() if value is not None}
    )
    command = shlex.split(args.evaluator, posix=os.name != "nt")
    if not command:
        raise EvaluatorError("the evaluator command is empty")

    session = OptimizationSession(problem, settings)
    while not session.done:
        candidates = session.ask()
        session.tell(_evaluate(command, candidates))
        if not args.quiet:
            print(
                f"generation {session.generation}/{settings.generations}: "
                f"{session.evaluations} evaluations, "
                f"{len(session.pareto_front())} solutions on the front",
                file=sys.stderr,
            )

    text = json.dumps(session.summary(), indent=2)
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as file:
                file.write(text + "\n")
        except OSError as error:
            raise EvaluatorError(f"cannot write result file: {error}") from None
    else:
        print(text)
    return 0


def _evaluate(command: list[str], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        process = subprocess.run(
            command,
            input=json.dumps({"candidates": candidates}),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as error:
        raise EvaluatorError(f"cannot start the evaluator: {error}") from None
    if process.returncode != 0:
        detail = process.stderr.strip() or "no error output"
        raise EvaluatorError(f"the evaluator exited with code {process.returncode}: {detail}")
    try:
        results = json.loads(process.stdout)["results"]
    except (json.JSONDecodeError, KeyError, TypeError):
        raise EvaluatorError(
            'the evaluator must print a JSON object with a "results" list on stdout'
        ) from None
    if not isinstance(results, list):
        raise EvaluatorError('"results" from the evaluator must be a list')
    return results


# --- serve -----------------------------------------------------------------


def _serve(args: argparse.Namespace) -> int:
    return serve(sys.stdin, sys.stdout)


def serve(requests: TextIO, responses: TextIO) -> int:
    """Answer one JSON request per line with one JSON response per line.

    Requests:  {"op": "start", "problem": {...}, "settings": {...}}
               {"op": "ask"}
               {"op": "tell", "results": [...]}
               {"op": "result"}
               {"op": "stop"}
    Responses: {"ok": true, ...} or {"ok": false, "error": "..."}
    """
    session: OptimizationSession | None = None
    for line in requests:
        if not line.strip():
            continue
        stop = False
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise SessionError("a request must be a JSON object")
            op = request.get("op")
            if op == "start":
                session = OptimizationSession(
                    ProblemSpec.from_dict(request.get("problem")),
                    Settings.from_dict(request.get("settings", {})),
                )
                response = {"settings": session.settings.to_dict()}
            elif op == "stop":
                stop = True
                response = {}
            elif op in ("ask", "tell", "result"):
                if session is None:
                    raise SessionError(f"'{op}' needs a session; send 'start' first")
                if op == "ask":
                    response = {"candidates": session.ask()}
                elif op == "tell":
                    results = request.get("results")
                    if not isinstance(results, list):
                        raise SessionError("'tell' needs a 'results' list")
                    session.tell(results)
                    response = {
                        "generation": session.generation,
                        "evaluations": session.evaluations,
                        "done": session.done,
                    }
                else:
                    response = session.summary()
            else:
                raise SessionError(f"unknown op: {op!r}")
            response = {"ok": True} | response
        except json.JSONDecodeError as error:
            response = {"ok": False, "error": f"request is not valid JSON: {error}"}
        except (SpecError, SessionError) as error:
            response = {"ok": False, "error": str(error)}
        responses.write(json.dumps(response) + "\n")
        responses.flush()
        if stop:
            break
    return 0


# --- algorithms ------------------------------------------------------------


def _algorithms(args: argparse.Namespace) -> int:
    from moohopper.algorithms import ALGORITHMS

    for info in ALGORITHMS.values():
        print(f"{info.name:8} {info.description}")
    return 0
