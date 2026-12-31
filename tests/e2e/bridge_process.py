from __future__ import annotations

import argparse
import contextlib
import io
import os
import queue
import struct
import sys
import tempfile
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from typing import Any

from bmaya_bridge import registry
from bmaya_bridge.errors import BridgeError, attach_stdout
from bmaya_bridge.journal import Journal
from bmaya_bridge.server import BridgeServer


def chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


ONE_PIXEL = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff"))
    + chunk(b"IEND", b"")
)


class MainThread:
    def __init__(self) -> None:
        self.jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        threading.Thread(target=self._loop, name="fake-main", daemon=True).start()

    def schedule(self, callback: Callable[[], None]) -> None:
        self.jobs.put(callback)

    def _loop(self) -> None:
        while True:
            self.jobs.get()()


@contextlib.contextmanager
def no_undo_chunk(name: str) -> Iterator[None]:
    yield


def execute_maya_code(params: dict[str, Any]) -> dict[str, Any]:
    namespace: dict[str, Any] = {"__name__": "__agent__"}
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(params.get("code") or "", "<agent>", "exec"), namespace)
    except BaseException as exc:
        attach_stdout(exc, out.getvalue())
        raise
    return {"stdout": out.getvalue(), "result": namespace.get("result"), "truncated": False}


def make_commands(scene: str) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    def get_scene_info(params: dict[str, Any]) -> dict[str, Any]:
        return {"file": scene, "nodes": [], "shown": 0, "total": 0}

    def get_object_info(params: dict[str, Any]) -> dict[str, Any]:
        raise BridgeError(
            f"No object named '{params.get('name')}' in the scene.",
            hint="`bmaya scene` lists the nodes.",
        )

    def undo(params: dict[str, Any]) -> dict[str, Any]:
        return {"undone": 0, "queue_empty": True}

    def get_model_views(params: dict[str, Any]) -> dict[str, Any]:
        time.sleep(2.5)
        handle, path = tempfile.mkstemp(suffix=".png")
        os.write(handle, ONE_PIXEL)
        os.close(handle)
        return {"path": path, "width": 1, "height": 1}

    def stop(params: dict[str, Any]) -> dict[str, Any]:
        return {"stopped": True}

    return {
        "get_scene_info": get_scene_info,
        "get_object_info": get_object_info,
        "execute_maya_code": execute_maya_code,
        "undo": undo,
        "get_model_views": get_model_views,
        "stop": stop,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", default="")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    commands = make_commands(args.scene)
    journal = Journal(registry.logs_dir())
    bridge = BridgeServer(
        journal,
        commands=lambda: commands,
        schedule=MainThread().schedule,
        undo_chunk=no_undo_chunk,
        timeout=args.timeout,
        maya_version="2027",
        scene=args.scene,
        no_undo_chunk=lambda: {"undo"},
        headless=args.headless,
    )
    port = bridge.start()
    print(f"READY {port} {bridge.pid}", flush=True)
    sys.stdin.read()
    bridge.stop()
    journal.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
