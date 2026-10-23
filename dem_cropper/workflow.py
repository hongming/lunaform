"""Presentation state for the three-step creation workflow."""

from __future__ import annotations


def step_states(current: int, count: int = 4) -> tuple[str, ...]:
    """Return completed/current/upcoming for each workflow step."""
    if not 0 <= current < count:
        raise ValueError("current step is outside the workflow")
    return tuple("completed" if index < current else "current" if index == current else "upcoming" for index in range(count))


def show_global_progress(current_step: int, busy: bool) -> bool:
    """Show DEM task progress only while work is running on the crop step."""
    return current_step == 0 and busy
