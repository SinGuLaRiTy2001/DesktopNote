"""Newer standard library features, for the Python versions the app supports (3.10 and later)."""
from __future__ import annotations

import sys
from typing import Callable, TypeVar

if sys.version_info >= (3, 12):
    from typing import override
else:
    _F = TypeVar("_F", bound=Callable)

    def override(method: _F) -> _F:
        """Marks a method that overrides one of its base class, as typing.override does from 3.12.

        Args:
            method: The overriding method.

        Returns:
            The method, unchanged.
        """
        return method

__all__ = ["override"]
