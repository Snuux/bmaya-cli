from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from bmaya_bridge.handlers import (
    _state,
    animation,
    bend,
    bind,
    bones,
    check,
    clips,
    diff,
    execute,
    export,
    fix,
    fold,
    game_export,
    helpers,
    keep,
    lod,
    mesh,
    meshload,
    meshsave,
    mirror,
    modeling,
    motion,
    objects,
    orient,
    over,
    pack,
    plot,
    rig,
    riglimits,
    scene,
    shape,
    skin,
    skinposes,
    status,
    textures,
    topology,
    transfer,
    unwrap,
    uv,
    viewport,
    views,
    wrap,
    wrap_points,
)
from bmaya_bridge.handlers._common import undo_off

Handler = Callable[[dict[str, Any]], dict[str, Any]]


def without_undo(handler: Handler) -> Handler:
    @functools.wraps(handler)
    def run(params: dict[str, Any]) -> dict[str, Any]:
        with undo_off():
            return handler(params)

    return run


def stateful(handler: Handler) -> Handler:
    """Runs a read with `--at` / `--with` applied and takes them back afterwards."""

    @functools.wraps(handler)
    def run(params: dict[str, Any]) -> dict[str, Any]:
        with _state.held(params) as state:
            result = handler(params)
        if state:
            result["state"] = state
        return result

    run.holds_state = True  # type: ignore[attr-defined]
    return run


# These leave the scene as it was but still touch undoable state on the way (camera swap,
# time change, FBX bake). Recording that would make `undo` revert them instead of the
# agent's last edit.
UNRECORDED: dict[str, Handler] = {
    "get_scene_info": without_undo(scene.get_scene_info),
    "get_textures": without_undo(textures.get_textures),
    "get_object_info": without_undo(stateful(objects.get_object_info)),
    "get_viewport_screenshot": without_undo(stateful(viewport.get_viewport_screenshot)),
    "render_frames": without_undo(stateful(viewport.render_frames)),
    "get_model_views": without_undo(stateful(views.get_model_views)),
    "audit_mesh": without_undo(stateful(mesh.audit_mesh)),
    "diff_mesh": without_undo(stateful(diff.diff_mesh)),
    "save_skin_poses": without_undo(stateful(skinposes.save_skin_poses)),
    "compare_skin_poses": without_undo(skinposes.compare_skin_poses),
    "check_lods": without_undo(stateful(lod.check_lods)),
    "get_animation_info": without_undo(animation.get_animation_info),
    "get_clips": without_undo(clips.get_clips),
    "plot_animation": without_undo(plot.plot_animation),
    "get_motion": without_undo(stateful(motion.get_motion)),
    "get_rig_info": without_undo(rig.get_rig_info),
    "check_rig_limits": without_undo(stateful(riglimits.check_rig_limits)),
    "get_bones": without_undo(bones.get_bones),
    "get_topology": without_undo(stateful(topology.get_topology)),
    "get_uv": without_undo(stateful(uv.get_uv)),
    "scene_status": without_undo(status.scene_status),
    "bake_uv": without_undo(uv.bake_uv),
    "get_skin_info": without_undo(stateful(skin.get_skin_info)),
    "get_skin_bend": without_undo(bend.get_skin_bend),
    "check_clothes": without_undo(over.check_clothes),
    "check_skin": without_undo(check.check_skin),
    "get_skin_fold": without_undo(fold.get_skin_fold),
    "save_skin_weights": without_undo(skin.save_skin_weights),
    "export_fbx": without_undo(stateful(export.export_fbx)),
    "export_gltf": without_undo(stateful(export.export_gltf)),
    "export_mesh": without_undo(meshsave.export_mesh),
    "plan_game_export": without_undo(game_export.plan_game_export),
    "export_game_file": without_undo(game_export.export_game_file),
}

COMMANDS: dict[str, Handler] = {
    **UNRECORDED,
    "execute_maya_code": execute.execute_maya_code,
    "edit_textures": textures.edit_textures,
    "remesh_mesh": modeling.remesh_mesh,
    "reduce_mesh": modeling.reduce_mesh,
    "make_lods": lod.make_lods,
    "cleanup_mesh": modeling.cleanup_mesh,
    "bake_occlusion": modeling.bake_occlusion,
    "edit_skin": skin.edit_skin,
    "mend_joints": check.mend_joints,
    "bind_skin": bind.bind_skin,
    "rebind_skin": skin.rebind_skin,
    "fix_skin": fix.fix_skin,
    "free_skin": keep.free_skin,
    "replay_skin": keep.replay_skin,
    "fold_skin": fold.fold_skin,
    "helper_joints": helpers.helper_joints,
    "shape_skin": shape.shape_skin,
    "set_pose": bones.set_pose,
    "orient_joints": orient.orient_joints,
    "mirror_node": mirror.mirror_node,
    "transfer_shapes": transfer.transfer_shapes,
    "unwrap_uv": unwrap.unwrap_uv,
    "pack_uv": pack.pack_uv,
    "wrap_mesh": wrap.wrap_mesh,
    "wrap_points": wrap_points.wrap_points,
    "edit_clip": clips.edit_clip,
    "scene_file": scene.scene_file,
    "import_gltf": scene.import_gltf,
    "import_mesh": meshload.import_mesh,
    "undo": scene.undo,
    "stop": scene.stop,
}

# Undo cannot run inside an open undo chunk, and scene file operations are not undoable.
NO_UNDO_CHUNK = frozenset({"undo", "scene_file", "stop", *UNRECORDED})
