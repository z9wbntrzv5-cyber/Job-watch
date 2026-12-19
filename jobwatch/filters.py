"""Decide whether a job title is a NERC control-room style role."""
from __future__ import annotations

import re


class RoleFilter:
    def __init__(self, roles_cfg: dict):
        c = lambda pats: [re.compile(p, re.I) for p in pats]  # noqa: E731
        self.strong = c(roles_cfg.get("strong", []))
        self.broad = c(roles_cfg.get("broad_at_grid_only", []))
        excl = list(roles_cfg.get("exclude", []))
        if not roles_cfg.get("include_power_plant_control_rooms", True):
            excl.append(r"\b(plant|station|unit|generating|combined cycle|hydro)\b.*\boperator")
            excl.append(r"\boperator\b.*\b(plant|station)\b")
        self.exclude = c(excl)

    def why(self, title: str, grid_only: bool = False) -> str | None:
        """Return the matching rule (for the dashboard), or None if the title doesn't qualify."""
        t = " ".join(title.split())
        if not t or any(p.search(t) for p in self.exclude):
            return None
        for p in self.strong:
            if p.search(t):
                return p.pattern
        if grid_only:
            for p in self.broad:
                if p.search(t):
                    return "grid-only employer: " + p.pattern
        return None

    def match(self, title: str, grid_only: bool = False) -> bool:
        return self.why(title, grid_only) is not None
