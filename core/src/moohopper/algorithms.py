"""The optimization algorithms on offer, built on pymoo."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from moohopper.problem import ProblemSpec, Settings, SpecError


@dataclass(frozen=True)
class AlgorithmInfo:
    name: str
    description: str
    build: Callable[[ProblemSpec, Settings, Any], Any]


def _nsga2(problem: ProblemSpec, settings: Settings, repair: Any) -> Any:
    from pymoo.algorithms.moo.nsga2 import NSGA2

    return NSGA2(pop_size=settings.population_size, repair=repair)


def _nsga3(problem: ProblemSpec, settings: Settings, repair: Any) -> Any:
    from pymoo.algorithms.moo.nsga3 import NSGA3
    from pymoo.util.ref_dirs import get_reference_directions

    ref_dirs = get_reference_directions(
        "energy", len(problem.objectives), settings.population_size, seed=1
    )
    return NSGA3(ref_dirs=ref_dirs, pop_size=settings.population_size, repair=repair)


ALGORITHMS: dict[str, AlgorithmInfo] = {
    info.name: info
    for info in (
        AlgorithmInfo("nsga2", "NSGA-II: general purpose, best for 2-3 objectives", _nsga2),
        AlgorithmInfo("nsga3", "NSGA-III: reference directions, for 3 or more objectives", _nsga3),
    )
}


def build_algorithm(problem: ProblemSpec, settings: Settings, repair: Any) -> Any:
    """Build the pymoo algorithm. `repair` is applied to every candidate before it is offered."""
    try:
        info = ALGORITHMS[settings.algorithm]
    except KeyError:
        raise SpecError(
            f"unknown algorithm '{settings.algorithm}' (available: {', '.join(ALGORITHMS)})"
        ) from None
    return info.build(problem, settings, repair)
