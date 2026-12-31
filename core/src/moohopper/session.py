"""Ask/tell optimization session.

The session never evaluates a candidate itself. A front end asks for the next
candidates, evaluates them however it likes (a Grasshopper definition, an
external program, ...) and tells the session the results.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from moohopper.algorithms import build_algorithm
from moohopper.problem import ProblemSpec, Settings


# A failed candidate is given this value on a hidden extra constraint, so it ranks below
# every candidate that was evaluated, feasible or not.
_FAILED = 1e30


class SessionError(RuntimeError):
    """The session was used out of order or given unusable results."""


# A variable with a step (every integer variable has one) is searched as the position of
# its value on the grid lower, lower + step, ...: a real number that is rounded. The range
# of positions is widened by just under a half at each end so that the first and last
# values are as likely as the ones between.
_GRID_MARGIN = 0.4999


def _rounding_repair(stepped: np.ndarray, last: np.ndarray) -> Any:
    from pymoo.core.repair import Repair

    class RoundToGrid(Repair):
        def _do(self, problem: Any, X: Any, **kwargs: Any) -> np.ndarray:
            X = np.array(X, dtype=float)
            X[:, stepped] = np.clip(np.round(X[:, stepped]), 0, last[stepped])
            return X

    return RoundToGrid()


class OptimizationSession:
    """One optimization run.

    Every design is evaluated at most once: when the search proposes a design that was
    evaluated before, the earlier result is reused and the front end is not asked again.

    With `history_file`, every evaluation is appended to that file as it arrives, one JSON
    object per line, after a first line describing the problem and the settings.
    """

    def __init__(
        self,
        problem: ProblemSpec,
        settings: Settings | None = None,
        history_file: str | Path | None = None,
    ) -> None:
        from pymoo.core.problem import Problem

        self.problem = problem
        self.settings = settings or Settings()
        self._signs = np.array(
            [1.0 if o.direction == "minimize" else -1.0 for o in problem.objectives]
        )
        variables = problem.variables
        self._lower = np.array([v.lower for v in variables])
        self._step = np.array(
            [v.step or (1.0 if v.type == "integer" else 0.0) for v in variables]
        )
        self._stepped = self._step > 0
        # the position of the last grid value that does not exceed upper
        span = np.array([v.upper - v.lower for v in variables])
        self._last = np.floor(span / np.where(self._stepped, self._step, 1.0) + 1e-9)
        self._pymoo_problem = Problem(
            n_var=len(variables),
            n_obj=len(problem.objectives),
            n_ieq_constr=len(problem.constraints) + 1,  # + the hidden "failed" constraint
            xl=np.where(self._stepped, -_GRID_MARGIN, self._lower),
            xu=np.where(self._stepped, self._last + _GRID_MARGIN, self._lower + span),
        )
        repair = _rounding_repair(self._stepped, self._last) if self._stepped.any() else None
        self._algorithm = build_algorithm(problem, self.settings, repair)
        self._algorithm.setup(
            self._pymoo_problem,
            termination=("n_gen", self.settings.generations),
            seed=self.settings.seed,
            verbose=False,
        )

        self.history: list[dict[str, Any]] = []  # every evaluation, in the order it was told
        self._seen: dict[tuple, dict[str, Any]] = {}  # variable values -> its history record
        self._history_file = None if history_file is None else Path(history_file)
        self._write_history(
            [{"type": "start", "problem": problem.to_dict(), "settings": self.settings.to_dict()}],
            mode="w",
        )

        # The batch handed out by ask() and waiting for tell(): the pymoo population, the
        # ids given to the rows that need evaluating, and the records reused for the rest.
        self._pending: Any = None
        self._pending_ids: dict[int, int] = {}  # row -> candidate id
        self._pending_known: dict[int, dict[str, Any]] = {}  # row -> history record
        self._upcoming: Any = None
        self._upcoming_known: dict[int, dict[str, Any]] = {}
        self._next_id = 0
        self._worst = np.zeros(len(problem.objectives))  # worst objective values seen (minimized form)
        self._any_succeeded = False
        self.generation = 0
        self.evaluations = 0
        self.failures = 0
        self.reused = 0  # proposals answered from an earlier evaluation instead of a new one
        # True when the run ended early because no unevaluated design is left to try,
        # which happens when the variables allow only a few combinations.
        self.exhausted = False
        self._prepare_next()

    @property
    def done(self) -> bool:
        return self._pending is None and self._upcoming is None

    def _prepare_next(self) -> None:
        """Fetch the next candidates ahead of time, so `done` knows whether there are any.

        A generation made up only of designs evaluated before needs nothing from the
        front end; it is settled here and the one after it is fetched.
        """
        self._upcoming = None
        while self._algorithm.has_next():
            upcoming = self._algorithm.ask()
            if upcoming is None or len(upcoming) == 0:
                self.exhausted = True
                return
            rows = upcoming.get("X")
            known = {}
            for row in range(len(rows)):
                record = self._seen.get(self._key(rows[row]))
                if record is not None:
                    known[row] = record
            if len(known) < len(rows):
                self._upcoming, self._upcoming_known = upcoming, known
                return
            self._commit(upcoming, [known[row] for row in range(len(rows))])
            self.reused += len(rows)

    def ask(self) -> list[dict[str, Any]]:
        """Return the next candidates to evaluate: [{"id": int, "variables": {name: value}}]."""
        if self._pending is not None:
            raise SessionError("the previous candidates have not been told yet")
        if self.done:
            raise SessionError("the optimization has finished")
        self._pending, self._upcoming = self._upcoming, None
        self._pending_known = self._upcoming_known
        rows = self._pending.get("X")
        self._pending_ids = {}
        for row in range(len(rows)):
            if row not in self._pending_known:
                self._pending_ids[row] = self._next_id
                self._next_id += 1
        return [
            {"id": candidate_id, "variables": self._variables(rows[row])}
            for row, candidate_id in self._pending_ids.items()
        ]

    def tell(self, results: list[dict[str, Any]]) -> None:
        """Report results: [{"id": int, "objectives": {name: value}, "constraints": {name: value}}].

        A candidate that could not be evaluated is reported as {"id": int, "failed": true}.
        It is treated as worse than every evaluated candidate and the search goes on.
        Every candidate from the last ask() must be reported exactly once.
        """
        if self._pending is None:
            raise SessionError("there are no candidates waiting for results; call ask first")
        by_id: dict[int, dict[str, Any]] = {}
        for result in results:
            if not isinstance(result, dict) or "id" not in result:
                raise SessionError("every result needs an 'id'")
            if result["id"] in by_id:
                raise SessionError(f"candidate {result['id']} was reported twice")
            by_id[result["id"]] = result
        expected = list(self._pending_ids.values())
        missing = [i for i in expected if i not in by_id]
        if missing:
            raise SessionError(f"missing results for candidates: {missing}")
        unexpected = sorted(set(by_id) - set(expected), key=str)
        if unexpected:
            raise SessionError(f"results for unknown candidates: {unexpected}")

        # Check and convert everything before changing any state, so that a rejected
        # tell() leaves the session as it was.
        objective_names = [o.name for o in self.problem.objectives]
        constraint_names = [c.name for c in self.problem.constraints]
        rows = self._pending.get("X")
        new_records: dict[int, dict[str, Any]] = {}
        for row, candidate_id in self._pending_ids.items():
            result = by_id[candidate_id]
            record: dict[str, Any] = {
                "type": "evaluation",
                "id": candidate_id,
                "generation": self.generation + 1,
                "variables": self._variables(rows[row]),
                "failed": result.get("failed") is True,
            }
            if not record["failed"]:
                objectives = self._values(result, "objectives", objective_names)
                record["objectives"] = dict(zip(objective_names, objectives))
                constraints = (
                    self._values(result, "constraints", constraint_names) if constraint_names else []
                )
                if constraint_names:
                    record["constraints"] = dict(zip(constraint_names, constraints))
                record["feasible"] = all(value <= 0 for value in constraints)
            new_records[row] = record

        self._write_history(list(new_records.values()), mode="a")
        for row, record in new_records.items():
            self.history.append(record)
            self._seen[self._key(rows[row])] = record
        self.evaluations += len(new_records)
        self.failures += sum(record["failed"] for record in new_records.values())
        self.reused += len(self._pending_known)

        records = {**self._pending_known, **new_records}
        pending = self._pending
        self._pending = None
        self._pending_ids = {}
        self._pending_known = {}
        self._commit(pending, [records[row] for row in range(len(rows))])
        self._prepare_next()

    def _commit(self, population: Any, records: list[dict[str, Any]]) -> None:
        """Give pymoo the results for one generation; records[i] belongs to row i."""
        from pymoo.core.evaluator import Evaluator
        from pymoo.problems.static import StaticProblem

        constraint_names = [c.name for c in self.problem.constraints]
        failed = np.array([record["failed"] for record in records])
        F = np.zeros((len(records), len(self.problem.objectives)))
        G = np.zeros((len(records), len(constraint_names) + 1))
        for row, record in enumerate(records):
            if record["failed"]:
                G[row, -1] = _FAILED
                continue
            F[row] = self._signs * [record["objectives"][o.name] for o in self.problem.objectives]
            if constraint_names:
                G[row, :-1] = [record["constraints"][name] for name in constraint_names]
        if not failed.all():
            worst = F[~failed].max(axis=0)
            self._worst = np.maximum(self._worst, worst) if self._any_succeeded else worst
            self._any_succeeded = True
        # Failed candidates have no objective values; give them the worst seen so far so
        # that they cannot distort the scale of the objectives.
        F[failed] = self._worst
        Evaluator().eval(StaticProblem(self._pymoo_problem, F=F, G=G), population)
        self._algorithm.tell(infills=population)
        self.generation += 1

    def _write_history(self, lines: list[dict[str, Any]], mode: str) -> None:
        if self._history_file is None or not lines:
            return
        try:
            with open(self._history_file, mode, encoding="utf-8") as file:
                file.writelines(json.dumps(line) + "\n" for line in lines)
        except OSError as error:
            raise SessionError(f"cannot write the history file: {error}") from None

    def _key(self, row: np.ndarray) -> tuple:
        return tuple(self._variables(row).values())

    def pareto_front(self) -> list[dict[str, Any]]:
        """The non-dominated solutions found so far."""
        opt = self._algorithm.opt
        if opt is None or len(opt) == 0 or opt.get("F")[0] is None:
            return []
        X = np.atleast_2d(opt.get("X"))
        F = np.atleast_2d(opt.get("F")) * self._signs
        G = np.atleast_2d(opt.get("G"))
        front = []
        for index in range(len(X)):
            if G[index, -1] > 0:  # a failed candidate; only "best" when nothing has succeeded
                continue
            solution: dict[str, Any] = {
                "variables": self._variables(X[index]),
                "objectives": {
                    o.name: float(F[index, j]) for j, o in enumerate(self.problem.objectives)
                },
            }
            if self.problem.constraints:
                solution["constraints"] = {
                    c.name: float(G[index, j]) for j, c in enumerate(self.problem.constraints)
                }
                solution["feasible"] = bool(np.all(G[index, :-1] <= 0))
            front.append(solution)
        return front

    def summary(self) -> dict[str, Any]:
        return {
            "problem": self.problem.to_dict(),
            "settings": self.settings.to_dict(),
            "generation": self.generation,
            "evaluations": self.evaluations,
            "failures": self.failures,
            "reused": self.reused,
            "done": self.done,
            "exhausted": self.exhausted,
            "pareto_front": self.pareto_front(),
        }

    def _variables(self, row: np.ndarray) -> dict[str, float | int]:
        """Turn the search's own numbers into the values of the variables."""
        values: dict[str, float | int] = {}
        for j, variable in enumerate(self.problem.variables):
            if not self._stepped[j]:
                values[variable.name] = float(row[j])
                continue
            # rounding removes the noise of binary arithmetic, e.g. 0.1 * 3 = 0.30000000000000004
            value = round(float(self._lower[j] + round(row[j]) * self._step[j]), 12)
            values[variable.name] = int(round(value)) if variable.type == "integer" else value
        return values

    @staticmethod
    def _values(result: dict[str, Any], key: str, names: list[str]) -> list[float]:
        given = result.get(key)
        if not isinstance(given, dict):
            raise SessionError(f"candidate {result['id']}: '{key}' must be an object of name: value")
        values = []
        for name in names:
            value = given.get(name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise SessionError(
                    f"candidate {result['id']}: {key} '{name}' must be a finite number, got {value!r}"
                )
            values.append(float(value))
        return values
