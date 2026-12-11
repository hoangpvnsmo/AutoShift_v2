"""Hard rule checking, independent of SQLite and CP-SAT."""

from .validator import validate, ValidationResult, Violation

__all__ = ["validate", "ValidationResult", "Violation"]
