"""Problem and settings definitions, readable from plain JSON-style dicts."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


class SpecError(ValueError):
    """A problem or settings definition is invalid."""


@dataclass(frozen=True)
class Variable:
    """A continuous design variable with bounds."""

    name: str
    lower: float
    upper: float


@dataclass(frozen=True)
class Objective:
    name: str
    direction: str = "minimize"  # "minimize" or "maximize"


@dataclass(frozen=True)
class Constraint:
    """An inequality constraint. A candidate is feasible when its value is <= 0."""

    name: str


@dataclass(frozen=True)
class ProblemSpec:
    variables: tuple[Variable, ...]
    objectives: tuple[Objective, ...]
    constraints: tuple[Constraint, ...] = ()

    def __post_init__(self) -> None:
        if not self.variables:
            raise SpecError("a problem needs at least one variable")
        if not self.objectives:
            raise SpecError("a problem needs at least one objective")
        for kind, items in (
            ("variable", self.variables),
            ("objective", self.objectives),
            ("constraint", self.constraints),
        ):
            names = [item.name for item in items]
            if any(not name for name in names):
                raise SpecError(f"every {kind} needs a name")
            duplicates = sorted({name for name in names if names.count(name) > 1})
            if duplicates:
                raise SpecError(f"duplicate {kind} name: {', '.join(duplicates)}")
        for variable in self.variables:
            if not variable.lower < variable.upper:
                raise SpecError(
                    f"variable '{variable.name}': lower ({variable.lower}) must be below upper ({variable.upper})"
                )
        for objective in self.objectives:
            if objective.direction not in ("minimize", "maximize"):
                raise SpecError(
                    f"objective '{objective.name}': direction must be 'minimize' or 'maximize', "
                    f"not '{objective.direction}'"
                )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProblemSpec:
        if not isinstance(data, dict):
            raise SpecError("a problem must be a JSON object")
        try:
            return cls(
                variables=tuple(
                    Variable(str(v["name"]), float(v["lower"]), float(v["upper"]))
                    for v in data.get("variables", [])
                ),
                objectives=tuple(
                    Objective(str(o["name"]), str(o.get("direction", "minimize")))
                    for o in data.get("objectives", [])
                ),
                constraints=tuple(Constraint(str(c["name"])) for c in data.get("constraints", [])),
            )
        except KeyError as error:
            raise SpecError(f"missing field {error} in problem definition") from None
        except (TypeError, ValueError) as error:
            raise SpecError(f"invalid problem definition: {error}") from None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Settings:
    algorithm: str = "nsga2"
    population_size: int = 40
    generations: int = 50
    seed: int | None = None

    def __post_init__(self) -> None:
        if self.population_size < 2:
            raise SpecError("population_size must be at least 2")
        if self.generations < 1:
            raise SpecError("generations must be at least 1")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        if not isinstance(data, dict):
            raise SpecError("settings must be a JSON object")
        known = {f for f in cls.__dataclass_fields__}
        unknown = sorted(set(data) - known)
        if unknown:
            raise SpecError(f"unknown setting: {', '.join(unknown)}")
        try:
            return cls(
                algorithm=str(data.get("algorithm", cls.algorithm)),
                population_size=int(data.get("population_size", cls.population_size)),
                generations=int(data.get("generations", cls.generations)),
                seed=None if data.get("seed") is None else int(data["seed"]),
            )
        except (TypeError, ValueError) as error:
            raise SpecError(f"invalid settings: {error}") from None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_problem_file(path: str | Path) -> tuple[ProblemSpec, dict[str, Any]]:
    """Read a problem file. Returns the problem and its optional "settings" object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise SpecError(f"cannot read problem file: {error}") from None
    except json.JSONDecodeError as error:
        raise SpecError(f"problem file is not valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise SpecError("a problem file must contain a JSON object")
    settings = data.get("settings", {})
    if not isinstance(settings, dict):
        raise SpecError("'settings' in a problem file must be a JSON object")
    return ProblemSpec.from_dict(data), settings
