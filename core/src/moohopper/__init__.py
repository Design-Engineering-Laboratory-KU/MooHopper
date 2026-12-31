"""MooHopper core: multi-objective optimization shared by all front ends."""

from importlib.metadata import PackageNotFoundError, version

from moohopper.problem import Constraint, Objective, ProblemSpec, Settings, SpecError, Variable
from moohopper.session import OptimizationSession, SessionError

try:
    # Set from the VERSION file at the repository root when the package is installed.
    __version__ = version("moohopper")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"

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
