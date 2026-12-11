"""Shared CP-SAT core; no database or workflow dependencies."""

from .engine import solve, SolveResult

__all__ = ["solve", "SolveResult"]
