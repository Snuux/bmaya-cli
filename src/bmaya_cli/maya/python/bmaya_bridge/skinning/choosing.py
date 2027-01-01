"""The best corrective shape for one pose: near to the elastic form as full as at rest, with no
more folds than before, and no harm to any other pose. The skin may go into itself: what is
folded away in a bend is there all the same."""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import numpy as np

from bmaya_bridge import bendreport
from bmaya_bridge.bendcheck import Skin
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.shapepose import Cone
from bmaya_bridge.skinning.shaping import RECIPES, Patch, Recipe, before_skin
from bmaya_bridge.wrapping.mesh import Points

TRIES = ((1.0, 1.0), (1.0, 0.5), (1.0, 0.0), (0.75, 1.0), (0.5, 1.0))
"""How much of the way to the elastic form, and how much of the volume that is still lost then.
Elastic flesh keeps its form, not its volume, so the rest comes from a push outward."""
MOST_PUSH = 0.35
"""Radii of the limb: a bend that needs more to be full has no good form under it."""
HALVINGS = 10
REACHES = (1.0, 0.8, 0.6, 0.45)
"""How far from its pose the shape is felt, as a share of the way from the bind pose."""

Scores = dict[tuple[str, str, str], tuple[float, float]]


class State(NamedTuple):
    """The skin in one pose without the shape; `blend` is what the skin does to a small offset
    at every vertex."""

    pose: Pose
    points: Points
    moves: np.ndarray
    blend: np.ndarray


class Side(NamedTuple):
    """`image` makes the offsets of this side of the ones the shape is made with."""

    cone: Cone
    image: Callable[[Points], Points]


class Shape(NamedTuple):
    """`offsets` are in the bind pose, one set for each side. `gap` is how far the skin stands
    from the elastic form, before and after, in radii of the limb."""

    offsets: list[Points]
    recipe: Recipe
    strength: float
    reach: float
    gap: tuple[float, float]


class Spoiled(NamedTuple):
    """What a shape would make worse, in the unit of the measure."""

    place: str
    measure: str
    pose: str
    was: float
    now: float


class Trial(NamedTuple):
    loss: float
    recipe: Recipe
    strength: float
    offsets: Points
    gap: float = 0.0
    worst: float = 0.0
    folded: float = 0.0


class Chooser:
    """`goal` is the elastic form, NaN where it is not known."""

    def __init__(self, skin: Skin, patch: Patch, place: str, state: State, goal: Points) -> None:
        self.skin = skin
        self.patch = patch
        self.place = place
        self.state = state
        self.known = np.isfinite(goal).all(axis=1)
        whole = np.where(self.known[:, None], goal, state.points)
        self.elastic = np.where(self.known[:, None], self.filled(whole, 1.0), np.nan)
        self.areas = skin.areas_at * patch.fade * self.known
        self.was = self.scores(state, state.points)
        self.gap = self.gap_of(state.points)
        self.uneven = patch.uneven(state.points)

    def scores(self, state: State, points: Points) -> Scores:
        return bendreport.scores(self.skin.measure(state.pose, points, state.moves))

    def gap_of(self, points: Points) -> float:
        off = np.where(self.known[:, None], self.elastic - points, 0.0)
        mean = (self.areas * (off**2).sum(axis=1)).sum() / self.areas.sum()
        return float(np.sqrt(mean)) / self.patch.radius

    def worst(self, scores: Scores) -> float:
        return max(at for (place, _, _), (_, at) in scores.items() if place == self.place)

    def filled(self, points: Points, share: float) -> Points:
        """The skin pushed outward until it has this share of its lost volume back."""
        if self.place not in self.skin.rims:
            return points
        left = self.skin.left(self.place, points)
        if share <= 0.0 or left >= 100.0:
            return points
        wanted = left + share * (100.0 - left)
        out = self.patch.radius * self.patch.outward(points)
        low, high = 0.0, MOST_PUSH
        for _ in range(HALVINGS):
            middle = (low + high) / 2.0
            if self.skin.left(self.place, points + middle * out) < wanted:
                low = middle
            else:
                high = middle
        return points + low * out

    def trials(self) -> tuple[list[Trial], list[tuple[float, Spoiled]]]:
        """The shapes that make the pose better, the best first, and what spoils the others."""
        state = self.state
        found, spoiled = [], []
        for recipe in RECIPES:
            way = self.patch.way(state.points, self.elastic, recipe)
            for strength, full in TRIES:
                points = self.filled(state.points + strength * way, full)
                offsets = before_skin(points - state.points, state.blend)
                trial = Trial(0.0, recipe, strength, offsets)
                trial, harm = self.judged(trial)
                if harm:
                    spoiled.append((trial.loss, harm))
                elif self.better(trial):
                    found.append(trial)
        found.sort(key=lambda trial: trial.loss)
        return found, spoiled

    def judged(self, trial: Trial) -> tuple[Trial, Spoiled | None]:
        state = self.state
        points = state.points + carried(trial.offsets, state.blend)
        now = self.scores(state, points)
        gap, worst = self.gap_of(points), self.worst(now)
        loss = (
            gap / self.gap + worst / self.worst(self.was) + self.patch.uneven(points) / self.uneven
        )
        fold = (self.place, "crease", state.pose.name)
        folded = now[fold][1] - self.was[fold][1] if fold in self.was else 0.0
        return trial._replace(loss=loss, gap=gap, worst=worst, folded=folded), worse(self.was, now)

    def better(self, trial: Trial) -> bool:
        """A sharper fold is taken only for as much less of the worst trouble."""
        less = self.worst(self.was) - trial.worst
        return trial.gap < self.gap and less >= max(0.0, trial.folded - bendreport.CHANGED)

    def choose(self, states: list[State], sides: list[Side]) -> Shape | Spoiled | None:
        """None when no shape is nearer to the elastic form."""
        trials, spoiled = self.trials()
        before = [self.scores(state, state.points) for state in states]
        for trial in trials:
            offsets = [side.image(trial.offsets) for side in sides]
            for reach in REACHES:
                harm = self.harm(states, before, sides, offsets, reach)
                if harm is None:
                    return Shape(
                        offsets,
                        trial.recipe,
                        trial.strength,
                        reach,
                        (self.gap, trial.gap),
                    )
                spoiled.append((trial.loss, harm))
        return min(spoiled, key=lambda one: one[0])[1] if spoiled else None

    def harm(
        self,
        states: list[State],
        before: list[Scores],
        sides: list[Side],
        offsets: list[Points],
        reach: float,
    ) -> Spoiled | None:
        for state, was in zip(states, before, strict=True):
            points = state.points.copy()
            for side, own in zip(sides, offsets, strict=True):
                share = side.cone.share(state.moves, reach)
                points += share * carried(own, state.blend)
            harm = worse(was, self.scores(state, points))
            if harm:
                return harm
        return None


def worse(was: Scores, now: Scores) -> Spoiled | None:
    """The measure that got worse than before and than hand-made skins have it, the worst one."""
    found = [
        (at, Spoiled(*key, was[key][0], value))
        for key, (value, at) in now.items()
        if at > max(1.0, was[key][1] + bendreport.CHANGED)
    ]
    return max(found, key=lambda one: one[0])[1] if found else None


def carried(offsets: Points, blend: np.ndarray) -> Points:
    return np.einsum("ni,nik->nk", offsets, blend)
