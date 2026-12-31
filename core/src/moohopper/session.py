"""Ask/tell optimization session.

The session never evaluates a candidate itself. A front end asks for the next
candidates, evaluates them however it likes (a Grasshopper definition, an
external program, ...) and tells the session the results.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from moohopper.algorithms import build_algorithm
from moohopper.problem import ProblemSpec, Settings


class SessionError(RuntimeError):
    """The session was used out of order or given unusable results."""


class OptimizationSession:
    def __init__(self, problem: ProblemSpec, settings: Settings | None = None) -> None:
        from pymoo.core.problem import Problem

        self.problem = problem
        self.settings = settings or Settings()
        self._signs = np.array(
            [1.0 if o.direction == "minimize" else -1.0 for o in problem.objectives]
        )
        self._pymoo_problem = Problem(
            n_var=len(problem.variables),
            n_obj=len(problem.objectives),
            n_ieq_constr=len(problem.constraints),
            xl=np.array([v.lower for v in problem.variables]),
            xu=np.array([v.upper for v in problem.variables]),
        )
        self._algorithm = build_algorithm(problem, self.settings)
        self._algorithm.setup(
            self._pymoo_problem,
            termination=("n_gen", self.settings.generations),
            seed=self.settings.seed,
            verbose=False,
        )
        self._pending: Any = None
        self._pending_ids: list[int] = []
        self._next_id = 0
        self.generation = 0
        self.evaluations = 0

    @property
    def done(self) -> bool:
        return self._pending is None and not self._algorithm.has_next()

    def ask(self) -> list[dict[str, Any]]:
        """Return the next candidates to evaluate: [{"id": int, "variables": {name: value}}]."""
        if self._pending is not None:
            raise SessionError("the previous candidates have not been told yet")
        if self.done:
            raise SessionError("the optimization has finished")
        self._pending = self._algorithm.ask()
        rows = self._pending.get("X")
        self._pending_ids = list(range(self._next_id, self._next_id + len(rows)))
        self._next_id += len(rows)
        return [
            {"id": candidate_id, "variables": self._variables(row)}
            for candidate_id, row in zip(self._pending_ids, rows)
        ]

    def tell(self, results: list[dict[str, Any]]) -> None:
        """Report results: [{"id": int, "objectives": {name: value}, "constraints": {name: value}}].

        Every candidate from the last ask() must be reported exactly once.
        """
        from pymoo.core.evaluator import Evaluator
        from pymoo.problems.static import StaticProblem

        if self._pending is None:
            raise SessionError("there are no candidates waiting for results; call ask first")
        by_id: dict[int, dict[str, Any]] = {}
        for result in results:
            if not isinstance(result, dict) or "id" not in result:
                raise SessionError("every result needs an 'id'")
            if result["id"] in by_id:
                raise SessionError(f"candidate {result['id']} was reported twice")
            by_id[result["id"]] = result
        missing = [i for i in self._pending_ids if i not in by_id]
        if missing:
            raise SessionError(f"missing results for candidates: {missing}")
        unexpected = sorted(set(by_id) - set(self._pending_ids), key=str)
        if unexpected:
            raise SessionError(f"results for unknown candidates: {unexpected}")

        objective_names = [o.name for o in self.problem.objectives]
        constraint_names = [c.name for c in self.problem.constraints]
        F = np.array(
            [self._values(by_id[i], "objectives", objective_names) for i in self._pending_ids]
        )
        static: dict[str, np.ndarray] = {"F": F * self._signs}
        if constraint_names:
            static["G"] = np.array(
                [self._values(by_id[i], "constraints", constraint_names) for i in self._pending_ids]
            )
        Evaluator().eval(StaticProblem(self._pymoo_problem, **static), self._pending)
        self._algorithm.tell(infills=self._pending)
        self.evaluations += len(self._pending_ids)
        self.generation += 1
        self._pending = None
        self._pending_ids = []

    def pareto_front(self) -> list[dict[str, Any]]:
        """The non-dominated solutions found so far."""
        opt = self._algorithm.opt
        if opt is None or len(opt) == 0 or opt.get("F")[0] is None:
            return []
        X = np.atleast_2d(opt.get("X"))
        F = np.atleast_2d(opt.get("F")) * self._signs
        G = np.atleast_2d(opt.get("G")) if self.problem.constraints else None
        front = []
        for index in range(len(X)):
            solution: dict[str, Any] = {
                "variables": self._variables(X[index]),
                "objectives": {
                    o.name: float(F[index, j]) for j, o in enumerate(self.problem.objectives)
                },
            }
            if G is not None:
                solution["constraints"] = {
                    c.name: float(G[index, j]) for j, c in enumerate(self.problem.constraints)
                }
                solution["feasible"] = bool(np.all(G[index] <= 0))
            front.append(solution)
        return front

    def summary(self) -> dict[str, Any]:
        return {
            "problem": self.problem.to_dict(),
            "settings": self.settings.to_dict(),
            "generation": self.generation,
            "evaluations": self.evaluations,
            "done": self.done,
            "pareto_front": self.pareto_front(),
        }

    def _variables(self, row: np.ndarray) -> dict[str, float]:
        return {v.name: float(row[j]) for j, v in enumerate(self.problem.variables)}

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
