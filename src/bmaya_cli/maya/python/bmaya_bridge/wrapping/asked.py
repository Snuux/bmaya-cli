"""What the caller asks of a wrap besides the two meshes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.mesh import Index, Points

Progress = Callable[[str, float, Points], bool]
"""Called after every round with the stage name, the share done and the current points.

Return False to stop the wrap; it then raises Cancelled.
"""

FEATHER = 0.03
"""How far a held border that stands off the target blends into the wrapped part, along the
surface, in base diagonals (about 6 cm on a body)."""


class Cancelled(Exception):  # noqa: N818 - reads as "the wrap was cancelled"
    """The progress callback asked to stop."""


@dataclass(frozen=True)
class Marks:
    """Point pairs: a spot on the base (corner vertices and weights) and where it must land."""

    corners: Index
    weights: NDArray[np.float64]
    targets: Points

    @classmethod
    def at_vertices(cls, vertices: object, targets: object) -> Marks:
        ids = np.asarray(vertices, dtype=np.int64).reshape(-1, 1)
        return cls(ids, np.ones((len(ids), 1)), np.asarray(targets, dtype=np.float64))

    def joined(self, vertices: Index, targets: Points) -> Marks:
        """These marks and those of single vertices."""
        corners = np.repeat(vertices[:, None], self.corners.shape[1], axis=1)
        weights = np.zeros(corners.shape)
        weights[:, 0] = 1.0
        return Marks(
            np.concatenate([self.corners, corners]),
            np.concatenate([self.weights, weights]),
            np.concatenate([self.targets, targets]),
        )

    def on(self, points: Points) -> Points:
        return np.asarray(np.einsum("kc,kcd->kd", self.weights, points[self.corners]))

    def __len__(self) -> int:
        return len(self.targets)


@dataclass(frozen=True)
class Masks:
    """Per-vertex roles. Free vertices are not pulled to the target; kept ones do not move.
    Lumped ones, fingers that are one lump on the target, are pulled only where they lie: the skin
    of the lump over the gaps between them would bend them sideways.

    Where the kept border stands off the target, the wrap fades in over `feather` base diagonals.
    `mirror` gives each vertex's twin across the plane where coordinate `mirror_axis` is 0; the
    change from the base is then exactly symmetric, so the base should be too.
    """

    free: NDArray[np.bool_] | None = None
    keep: NDArray[np.bool_] | None = None
    feather: float = FEATHER
    mirror: Index | None = None
    mirror_axis: int = 0
    lumped: NDArray[np.bool_] | None = None

    def __post_init__(self) -> None:
        for name in ("keep", "free", "lumped"):
            named = getattr(self, name)
            if self.mirror is not None and named is not None:
                assert np.array_equal(named, named[self.mirror]), (
                    f"mirror needs {name} to name both twins"
                )
