"""A body of elastic flesh round one joint: where the skin goes when the bones carry the flesh
next to them and the rest keeps its shape as well as it can."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from bmaya_bridge.skinning.binding import NoBones
from bmaya_bridge.skinning.bones import Skeleton, held_values, hold
from bmaya_bridge.skinning.volume import Mask, Points, Volume
from bmaya_bridge.wrapping.mesh import Mesh

ROUNDS = 40
STILL = 0.02
"""Settled when no block moves by more than this share of a small cube."""
HOLD = 10.0
"""How much harder a bone holds its blocks than neighbours hold each other."""


class Flesh:
    def __init__(self, mesh: Mesh, skeleton: Skeleton) -> None:
        self.volume = volume = Volume(mesh)
        holding = hold(skeleton, volume)
        self.held, values = held_values(holding.owner, len(skeleton.names))
        if not self.held.any():
            raise NoBones
        self.shares, reached = volume.spread(self.held, values)
        self.under, self.found = volume.under_skin(reached)

    def near(self, at: Points, reach: float) -> Near:
        gaps = np.linalg.norm(self.volume.at - at, axis=1)
        return Near(self, gaps < reach)


class Near:
    """The flesh near a place; what is farther only follows the bones."""

    def __init__(self, flesh: Flesh, inside: Mask) -> None:
        self.flesh = flesh
        volume = flesh.volume
        self.inside = np.flatnonzero(inside)
        joined = inside[volume.a] | inside[volume.b]
        self.pull = volume.pull[joined]
        n = len(volume.at)
        count = int(joined.sum())
        rows = np.tile(np.arange(count), 2)
        signs = np.repeat([1.0, -1.0], count)
        ends = np.r_[volume.a[joined], volume.b[joined]]
        self.apart = sp.csr_matrix((signs, (rows, ends)), (count, n))
        self.ends = abs(self.apart).T.tocsr()
        self.back = self.apart.T.tocsr()[self.inside]

        size = np.asarray(self.ends @ self.pull).ravel()
        stay = np.where(flesh.held, HOLD * size, 1e-6 * size + 1e-12)
        self.stay = stay[self.inside, None]
        whole = (self.back @ sp.diags(self.pull) @ self.apart).tocsr()
        self.outer = np.flatnonzero(~inside & (size > 0))
        self.to_outer = whole[:, self.outer]
        self.solver = splu(
            (whole[:, self.inside] + sp.diags(self.stay[:, 0])).tocsc(),
            permc_spec="MMD_AT_PLUS_A",
            diag_pivot_thresh=0.0,
            options={"SymmetricMode": True},
        )

    def turns(self, now: Points, rest: Points) -> Points:
        """The turn of every block that brings its joints to where they are now."""
        there = self.apart @ now
        each = self.pull[:, None, None] * rest[:, :, None] * there[:, None, :]
        both = (self.ends @ each.reshape(-1, 9)).reshape(-1, 3, 3)
        out = np.tile(np.eye(3), (len(both), 1, 1))
        used = np.flatnonzero(np.abs(both).sum((1, 2)) > 0)
        u, _, vt = np.linalg.svd(both[used])
        u[np.linalg.det(u @ vt) < 0, :, 2] *= -1
        out[used] = u @ vt
        return out

    def settle(self, moves: Points) -> Points:
        """Every vertex in the pose, NaN where no flesh is under it."""
        flesh, volume = self.flesh, self.flesh.volume
        x = volume.at
        blend = (flesh.shares @ moves.reshape(-1, 16)).reshape(-1, 4, 4)
        blend[blend[:, 3, 3] == 0] = np.eye(4)
        now = np.einsum("ni,nik->nk", np.c_[x, np.ones(len(x))], blend)[:, :3]
        now /= blend[:, 3, 3][:, None]
        goal = now[self.inside]
        rest = self.apart @ x
        for _ in range(ROUNDS):
            turn = self.turns(now, rest)
            middle = 0.5 * (self.ends.T @ turn.reshape(-1, 9)).reshape(-1, 3, 3)
            pull = self.pull[:, None] * np.einsum("ni,nik->nk", rest, middle)
            right = self.back @ pull + self.stay * goal - self.to_outer @ now[self.outer]
            new = self.solver.solve(right)
            change = float(np.abs(new - now[self.inside]).max())
            now[self.inside] = new
            if change < STILL * volume.grid.size:
                break

        turn = self.turns(now, rest)
        skin = volume.skin.points
        away = now - np.einsum("ni,nik->nk", x, turn)
        carried = (flesh.under @ np.c_[turn.reshape(-1, 9), away]).reshape(len(skin), -1)
        out = np.einsum("ni,nik->nk", skin, carried[:, :9].reshape(-1, 3, 3)) + carried[:, 9:]
        out[~flesh.found] = np.nan
        return out[volume.welded]
