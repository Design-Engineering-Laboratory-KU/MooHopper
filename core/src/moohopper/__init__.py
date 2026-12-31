"""MooHopper core: multi-objective optimization shared by all front ends."""

from moohopper.problem import Constraint, Objective, ProblemSpec, Settings, SpecError, Variable
from moohopper.session import OptimizationSession, SessionError

__version__ = "0.1.0"

__all__ = [
    "Constraint",
    "Objective",
    "OptimizationSession",
    "ProblemSpec",
    "SessionError",
    "Settings",
    "SpecError",
    "Variable",
    "__version__",
]
