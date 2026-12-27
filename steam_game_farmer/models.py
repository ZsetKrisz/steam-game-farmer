# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Small shared data models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Badge:
    """A game badge as shown on the Steam Community badge pages.
    
    ``drops_remaining`` is ``-1`` when it is not known (for example in
    whitelist mode), ``0`` when the set is complete and a positive number
    otherwise."""

    app_id: int
    name: str = ""
    drops_remaining: int = -1
    hours_played: float = 0.0

    @property
    def display_name(self) -> str:
        return self.name or f"App {self.app_id}"
