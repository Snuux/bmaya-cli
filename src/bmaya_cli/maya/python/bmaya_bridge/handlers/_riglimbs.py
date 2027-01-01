"""Which joints each control of a rig moves, found by moving it a little, whatever the names."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Collection, Iterator
from typing import NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import riglimits
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _drivers, _state
from bmaya_bridge.handlers._common import dag_path, display_name, plug_of, resolve, split_names
from bmaya_bridge.handlers.rig import (
    constraint_targets,
    has_curve_shape,
    is_driven,
    key_curves,
    scope_of,
    touches,
)

AXES = "xyz"
NUDGE = 0.02
NUDGE_TURN = 5.0
PROBES = (0.35, 0.7, 1.0)
"""Shares of a whole trip at which it is also looked what moves, for what joins in late."""
MOVED = 1e-4
TURNED = 0.02
SAME_PLACE = 0.01
NEAR_LIMB = 0.5
"""A limb that stands apart hangs on a joint nearer than this share of its two first bones."""
LIMB_BONES = 2
LONGEST_BRANCH = 3

IK = "ik"
POLE = "pole"
FK = "fk"
BODY = "body"
LOOSE = "loose"
SMALL = "small"
IDLE = "idle"


class Skeleton(NamedTuple):
    """The joints that are looked at, parents first; `parents` are indices, -1 for none."""

    paths: list[str]
    dags: list[om.MDagPath]
    parents: list[int]
    kids: list[list[int]]


class Handle(NamedTuple):
    path: str
    chain: list[str]
    end: str
    poles: list[str]
    drivers: list[str]


class Control:
    """A control with its free channels, moved by the numbers of its plugs: centimeters, radians."""

    def __init__(self, path: str, places: list[str], turns: list[str]) -> None:
        self.path = path
        self.name = display_name(path)
        self.places = places
        self.turns = turns
        self.plugs = {attr: plug_of(f"{path}.{attr}") for attr in (*places, *turns)}
        self.rest = {attr: plug.asDouble() for attr, plug in self.plugs.items()}
        matrix = om.MMatrix(cmds.getAttr(path + ".matrix"))
        over = matrix.inverse() * om.MMatrix(cmds.getAttr(path + ".worldMatrix"))
        self.over = np.array(list(over)).reshape(4, 4)[:3, :3]

    def set(self, values: dict[str, float]) -> bool:
        """Moves the control from where it stood; False when a limit of a channel stops it."""
        reached = True
        for attr, plug in self.plugs.items():
            goal = self.rest[attr] + values.get(attr, 0.0)
            plug.setDouble(goal)
            reached = reached and abs(plug.asDouble() - goal) < 1e-6 * max(1.0, abs(goal))
        return reached

    def shifted(self, offset: np.ndarray) -> dict[str, float]:
        """The channels that move the control by `offset`, a vector of the world."""
        local = offset @ np.linalg.inv(self.over)
        return {"translate" + axis.upper(): float(local[AXES.index(axis)]) for axis in AXES}

    def ways(self) -> dict[str, Callable[[float], dict[str, float]]]:
        """The directions the control can go: along the world's axes, or along those of its own
        channels when some of them are not free."""
        found: dict[str, Callable[[float], dict[str, float]]] = {}
        if len(self.places) == 3:
            for index, axis in enumerate(AXES):
                for sign, way in (("+", 1.0), ("-", -1.0)):
                    unit = np.eye(3)[index] * way
                    found[sign + axis] = lambda size, unit=unit: self.shifted(unit * size)
            return found
        for attr in self.places:
            grown = float(np.linalg.norm(self.over["XYZ".index(attr[-1])])) or 1.0
            for sign, way in (("+", 1.0), ("-", -1.0)):
                found[f"{sign}t{attr[-1].lower()}"] = lambda size, attr=attr, way=way / grown: {
                    attr: size * way
                }
        return found

    def spins(self) -> dict[str, Callable[[float], dict[str, float]]]:
        return {
            f"{sign}r{attr[-1].lower()}": lambda size, attr=attr, way=way: {
                attr: float(np.radians(size)) * way
            }
            for attr in self.turns
            for sign, way in (("+", 1.0), ("-", -1.0))
        }


class Part(NamedTuple):
    """What a control does. `joints` are those that are measured, as indices into the skeleton,
    and `limb` holds them in that order; `runs` are the limbs it bends and `moved` the joints that
    go somewhere with it, as indices into the skeleton."""

    kind: str
    joints: list[int]
    limb: riglimits.Limb | None
    rest: riglimits.Pose | None
    turns: bool = False
    carried: tuple[int, int] = (-1, -1)
    runs: tuple[list[int], ...] = ()
    moved: frozenset[int] = frozenset()


def read_skeleton() -> Skeleton:
    """The joints that skins follow, and those over them, or every joint when nothing is skinned."""
    paths = cmds.ls(type="joint", long=True) or []
    used: set[str] = set()
    for cluster in cmds.ls(type="skinCluster") or []:
        for joint in cmds.ls(cmds.skinCluster(cluster, query=True, influence=True), long=True):
            while joint:
                used.add(joint)
                joint = joint.rpartition("|")[0]
    paths = [path for path in paths if path in used] or paths
    paths.sort(key=lambda path: (path.count("|"), path))
    index_of = {path: index for index, path in enumerate(paths)}
    parents = []
    kids: list[list[int]] = [[] for _ in paths]
    for index, path in enumerate(paths):
        over = path.rpartition("|")[0]
        while over and over not in index_of:
            over = over.rpartition("|")[0]
        parents.append(index_of.get(over, -1))
        if over:
            kids[parents[-1]].append(index)
    return Skeleton(paths, [dag_path(path) for path in paths], parents, kids)


def read_pose(dags: list[om.MDagPath]) -> riglimits.Pose:
    rows = [list(dag.inclusiveMatrix()) for dag in dags]
    return riglimits.pose_of(np.array(rows).reshape(-1, 4, 4))


def read_handles(root: str) -> tuple[list[Handle], list[str]]:
    """The handles that turn two bones or more, in the scope of the root, and those that are off."""
    scope = set(scope_of(root)) if root else set()
    found = []
    off = []
    for path in cmds.ls(type="ikHandle", long=True) or []:
        chain = cmds.ls(cmds.ikHandle(path, query=True, jointList=True) or [], long=True) or []
        effector = cmds.ikHandle(path, query=True, endEffector=True)
        ends = cmds.listConnections(effector + ".translateX", source=True, type="joint") or []
        if len(chain) < LIMB_BONES or not ends:
            continue
        poles = []
        drivers = []
        sources = cmds.listConnections(path, source=True, destination=False) or []
        for constraint in cmds.ls(sources, long=True, type="constraint") or []:
            is_pole = cmds.nodeType(constraint) == "poleVectorConstraint"
            (poles if is_pole else drivers).extend(constraint_targets(constraint, path))
        if not touches(scope, [path, *chain, *poles, *drivers]):
            continue
        if cmds.getAttr(path + ".ikBlend") <= 0:
            off.append(display_name(path))
        else:
            end = cmds.ls(ends[0], long=True)[0]
            found.append(Handle(path, chain, end, poles, drivers))
    return found, off


def place_of(path: str) -> np.ndarray:
    return np.array(cmds.getAttr(path + ".worldMatrix")[12:15])


def free_channels(path: str) -> tuple[list[str], list[str]]:
    keyable = cmds.listAttr(path, keyable=True, unlocked=True, scalar=True) or []
    free = [attr for attr in keyable if attr[:-1] in ("translate", "rotate")]
    free = [attr for attr in free if not is_driven(path, attr)]
    places = [attr for attr in free if attr.startswith("translate")]
    return places, [attr for attr in free if attr.startswith("rotate")]


def control_paths(root: str) -> list[str]:
    """What an animator moves: curves, and transforms that have keys, but no bare joints."""
    found = []
    for path in scope_of(root):
        curve = has_curve_shape(path)
        if curve or (cmds.nodeType(path) not in ("joint", "ikHandle") and key_curves(path)):
            found.append(path)
    return found


def without_control(handles: list[Handle], steered: set[str]) -> list[str]:
    """What moves the handles that no control moves: what they are tied to, else themselves."""
    found = []
    for handle in handles:
        if handle.path not in steered:
            found += [path for path in handle.drivers if any(free_channels(path))] or [handle.path]
        for pole in handle.poles:
            if pole not in steered and any(free_channels(pole)):
                found.append(pole)
    return list(dict.fromkeys(found))


def named_controls(text: str) -> list[str]:
    paths = [resolve(name) for name in split_names(text)]
    for path in paths:
        if not cmds.objectType(path, isAType="transform"):
            raise BridgeError(
                f"'{display_name(path)}' is a {cmds.nodeType(path)}, not a control.",
                hint="Name transforms: `bmaya rig ROOT` lists the controls.",
            )
        if not any(free_channels(path)):
            raise BridgeError(
                f"'{display_name(path)}' has no free translate or rotate channel.",
                hint=f"They are locked or driven: `bmaya object {display_name(path)}` shows by "
                "what. Name the control that drives it.",
            )
    return paths


@contextlib.contextmanager
def lifted(path: str) -> Iterator[Control]:
    """The control off its keys, free to be moved, and put back after."""
    places, turns = free_channels(path)
    held = [(f"{path}.{attr}", cmds.getAttr(f"{path}.{attr}")) for attr in (*places, *turns)]
    with _state.holding(held, None):
        yield Control(path, places, turns)


def led(joint: str, skeleton: Collection[str]) -> bool:
    """True for a helper that the turn of a joint of the skeleton moves: a point of an elbow, half
    a knuckle. What follows the place of something else can be torn off by it."""
    sources = _drivers.sources_of(joint, "translate")
    for plug in sources:
        node, _, attr = plug.partition(".")
        if not attr.startswith("rotate") or cmds.ls(node, long=True)[0] not in skeleton:
            return False
    return bool(sources)


class Finder:
    """Tells the controls of limbs from those of the body, of single bones and of nothing."""

    def __init__(self, skeleton: Skeleton, handles: list[Handle]) -> None:
        self.skeleton = skeleton
        self.rest = read_pose(skeleton.dags)
        spread = self.rest.at.max(axis=0) - self.rest.at.min(axis=0)
        self.size = float(np.linalg.norm(spread))
        index_of = {path: index for index, path in enumerate(skeleton.paths)}
        self.aside = {index for index, path in enumerate(skeleton.paths) if led(path, index_of)}
        self.chains: list[list[int]] = []
        self.handles: dict[int, Handle] = {}
        for handle in handles:
            chain = [index_of.get(path, -1) for path in (*handle.chain, handle.end)]
            if -1 in chain:
                chain = self.beside((*handle.chain, handle.end))
            if chain:
                self.chains.append(chain)
                self.handles[chain[0]] = handle

    def beside(self, paths: tuple[str, ...]) -> list[int]:
        """The joints at the same places as these: skinned ones that follow an IK chain."""
        spots = read_pose([dag_path(path) for path in paths]).at
        found = []
        for spot in spots:
            apart = np.linalg.norm(self.rest.at - spot, axis=1)
            nearest = int(apart.argmin())
            if apart[nearest] > SAME_PLACE * self.size or nearest in found:
                return []
            found.append(nearest)
        return found

    def pole_of(self, top: int) -> str:
        """The control that points the bend of the limb that starts at this joint."""
        handle = self.handles.get(top)
        return handle.poles[0] if handle and handle.poles else ""

    def locals(self, pose: riglimits.Pose) -> tuple[np.ndarray, np.ndarray]:
        """Place and axes of every joint in the space of its parent, or of the world."""
        over = np.array(self.skeleton.parents)
        held = over >= 0
        above = np.where(held, over, 0)
        apart = np.einsum("nij,nj->ni", pose.axes[above], pose.at - pose.at[above])
        axes = np.einsum("nij,nkj->nik", pose.axes, pose.axes[above])
        return np.where(held[:, None], apart, pose.at), np.where(
            held[:, None, None], axes, pose.axes
        )

    def bends(self, pose: riglimits.Pose) -> tuple[set[int], set[int]]:
        """The joints that slid on their parents, and those that turned on them."""
        rest_at, rest_axes = self.locals(self.rest)
        now_at, now_axes = self.locals(pose)
        slid = np.linalg.norm(now_at - rest_at, axis=1) > MOVED * self.size
        turns = riglimits.turned(
            riglimits.Pose(rest_at, rest_axes), riglimits.Pose(now_at, now_axes)
        )
        return set(np.flatnonzero(slid).tolist()), set(np.flatnonzero(turns > TURNED).tolist())

    def looked(
        self, control: Control, moves: list[dict[str, float]]
    ) -> tuple[set[int], set[int], set[int]]:
        """The joints that slid, turned and moved at all in any of the moves."""
        slid: set[int] = set()
        turned: set[int] = set()
        moved: set[int] = set()
        for move in moves:
            control.set(move)
            pose = read_pose(self.skeleton.dags)
            slides, turns = self.bends(pose)
            slid |= slides
            turned |= turns
            far = riglimits.moved(self.rest, pose) > MOVED * self.size
            moved |= set(np.flatnonzero(far).tolist())
        control.set({})
        return slid, turned, moved

    def below(self, joint: int) -> list[int]:
        """The longest way down from a joint, itself first."""
        best: list[int] = []
        for kid in self.skeleton.kids[joint]:
            branch = self.below(kid)
            if len(branch) > len(best):
                best = branch
        return [joint, *best]

    def runs(self, bent: set[int]) -> list[list[int]]:
        """The chains of bones among bent joints: those of the handles, else down the skeleton."""
        found = [chain for chain in self.chains if len(bent.intersection(chain[:-1])) > 0]
        taken = {joint for chain in found for joint in chain}
        for joint in sorted(bent - taken):
            if self.skeleton.parents[joint] in bent:
                continue
            line = [each for each in self.below(joint) if each in bent]
            last = self.skeleton.kids[line[-1]]
            if len(line) == LIMB_BONES and last:
                line.append(last[0])
            if len(line) > LIMB_BONES and not taken.intersection(line):
                found.append(line)
        return found

    def limbs(self, runs: list[list[int]]) -> list[list[int]]:
        """The runs that are limbs of their own: not further down another one, nor beside it."""
        kept: list[list[int]] = []
        for run in runs:
            tops = [each for each in kept if self.same_limb(each, run)]
            if not tops:
                kept.append(run)
        return kept

    def same_limb(self, one: list[int], other: list[int]) -> bool:
        near = SAME_PLACE * self.size
        ends = [(one[0], other[0]), (one[-1], other[-1])]
        if all(np.linalg.norm(self.rest.at[a] - self.rest.at[b]) < near for a, b in ends):
            return True
        return self.is_under(one[0], other[0]) or self.is_under(other[0], one[0])

    def is_under(self, joint: int, top: int) -> bool:
        while joint >= 0 and joint != top:
            joint = self.skeleton.parents[joint]
        return joint == top

    def socket(self, joint: int) -> int:
        """The joint that holds this one: its parent, or for the top of a limb that stands apart
        the nearest joint of another part of the skeleton."""
        if self.skeleton.parents[joint] >= 0 or len(self.below(joint)) <= LIMB_BONES:
            return self.skeleton.parents[joint]
        limb = riglimits.length_of(self.rest, self.below(joint)[: LIMB_BONES + 1])
        near = np.linalg.norm(self.rest.at - self.rest.at[joint], axis=1)
        for other in np.argsort(near).tolist():
            if near[other] > NEAR_LIMB * limb:
                break
            if near[other] > SAME_PLACE * self.size and not self.is_under(other, joint):
                return other
        return -1

    def is_root(self, joint: int) -> bool:
        """True for the top of a whole skeleton, which has nothing to come off."""
        return self.skeleton.parents[joint] < 0 and self.socket(joint) < 0

    def part_of(self, control: Control, asked: bool) -> Part:
        """What the control moves. It is left where it stood. One that was `asked` for by name
        is tested whatever it moves. The pose it starts from is read anew: a joint in a loop of
        IK and a constraint does not stand where it stood for the control before."""
        self.rest = read_pose(self.skeleton.dags)
        nudge = NUDGE * self.size
        slid, turned, moved = self.looked(control, [way(nudge) for way in control.ways().values()])
        spins = list(control.spins().values())
        spin_slid, spin_turned, spin_moved = self.looked(
            control, [spin(NUDGE_TURN) for spin in spins]
        )
        if not (moved or turned or slid or spin_moved or spin_turned):
            return Part(IDLE, [], None, None)

        runs = self.runs(turned | slid) if turned else []
        spin_runs = self.runs(spin_turned | spin_slid)
        most = max(len(self.limbs(runs)), len(self.limbs(spin_runs)))
        whole = all(self.is_root(joint) for joint in slid | turned | spin_slid | spin_turned)
        if (most > 1 or whole) and not asked:
            return Part(BODY, [], None, None)
        kind = FK
        if runs:
            still = {run[-1] for run in runs}.isdisjoint(moved)
            kind = POLE if still else IK

        carried = (-1, -1)
        if slid and not turned:
            top = min(slid)
            if (asked or len(self.below(top)) > LIMB_BONES) and self.socket(top) >= 0:
                carried = (top, self.socket(top))
        if not runs:
            least = 1 if asked else LIMB_BONES
            branches = [self.below(joint) for joint in sorted(spin_turned)]
            branches = [branch[: LONGEST_BRANCH + 1] for branch in branches if len(branch) > least]
            runs = spin_runs or branches[:1]
        if not runs:
            return Part(LOOSE if carried[0] >= 0 else SMALL, [], None, None, carried=carried)

        length = max(riglimits.length_of(self.rest, run) for run in runs)
        far = [spin(riglimits.TURN * share) for spin in spins for share in PROBES]
        if kind == IK:
            reach = riglimits.REACH * length
            far += [way(reach * share) for way in control.ways().values() for share in PROBES]
        late_slid, late_turned, _ = self.looked(control, far)
        joints = slid | turned | spin_slid | spin_turned | late_slid | late_turned
        part = self.measured(kind, joints, runs, bool(spin_turned), carried)
        return part._replace(moved=frozenset(moved | spin_moved))

    def measured(
        self,
        kind: str,
        bent: set[int],
        runs: list[list[int]],
        turns: bool,
        carried: tuple[int, int],
    ) -> Part:
        """The part with the joints that bend, those right below them and what holds them."""
        wanted = set(bent)
        for joint in bent:
            wanted.update(self.skeleton.kids[joint])
        for run in runs:
            wanted.update(run)
        sockets = {joint: self.socket(joint) for joint in wanted}
        joints = sorted(wanted | {over for over in sockets.values() if over >= 0})
        place = {joint: index for index, joint in enumerate(joints)}
        parents = [place.get(sockets.get(joint, -1), -1) for joint in joints]
        rest = riglimits.Pose(self.rest.at[joints], self.rest.axes[joints])
        chains = [[place[joint] for joint in run] for run in runs]
        aside = [index for index, joint in enumerate(joints) if joint in self.aside]
        limb = riglimits.limb_of(rest, parents, chains, aside)
        return Part(kind, joints, limb, rest, turns, carried, tuple(self.limbs(runs)))
