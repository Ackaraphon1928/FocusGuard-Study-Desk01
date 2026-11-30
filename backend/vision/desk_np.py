"""Typed wrappers over the NumPy calls the desk model uses.

numpy's own stubs for these functions are partially unknown to pyright strict (their overloads
mention ``Unknown``), so every call site would need an ignore. The ignores live here, once, and the
wrappers return ``NDArray[Any]`` so the geometry code stays strictly typed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

__all__ = ["broadcast_to", "clip", "concatenate", "ndim", "norm", "stack", "where"]


def where(condition: Any, x: Any, y: Any) -> NDArray[Any]:
    return np.where(condition, x, y)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def clip(a: NDArray[Any], low: Any, high: Any) -> NDArray[Any]:
    """Array inputs only: ``np.clip`` of a scalar returns a NumPy scalar, which this type would hide."""
    return np.clip(a, low, high)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def stack(arrays: Sequence[Any], axis: int = 0) -> NDArray[Any]:
    return np.stack(arrays, axis=axis)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def concatenate(arrays: Sequence[Any], axis: int = 0) -> NDArray[Any]:
    return np.concatenate(arrays, axis=axis)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def broadcast_to(a: Any, shape: Sequence[int] | tuple[int, ...]) -> NDArray[Any]:
    return np.broadcast_to(a, tuple(shape))  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def norm(x: Any, axis: int | None = None, keepdims: bool = False) -> Any:
    """``np.linalg.norm``: an array when ``axis`` is given, else a scalar."""
    return np.linalg.norm(x, axis=axis, keepdims=keepdims)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def ndim(a: Any) -> int:
    return int(np.ndim(a))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
