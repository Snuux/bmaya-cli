"""The bridge must start in a Maya without scipy: `wrap` and `skin --bind` import it on use."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[2] / "src/bmaya_cli/maya/python/bmaya_bridge"
PACKAGES = ("wrapping", "skinning")
NEEDS_SCIPY = ("scipy", *(f"bmaya_bridge.{name}" for name in PACKAGES))


def imported_at_load(node: ast.AST) -> Iterator[str]:
    """Modules that importing this file imports: not those inside functions or TYPE_CHECKING."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    if isinstance(node, ast.If) and ast.unparse(node.test) == "TYPE_CHECKING":
        return
    if isinstance(node, ast.Import):
        yield from (alias.name for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        yield from (f"{node.module}.{alias.name}" for alias in node.names)
    for child in ast.iter_child_nodes(node):
        yield from imported_at_load(child)


def test_nothing_outside_the_scipy_packages_imports_scipy_at_load() -> None:
    files = [path for path in BRIDGE.rglob("*.py") if path.parent.name not in PACKAGES]
    found = [
        f"{path.relative_to(BRIDGE).as_posix()}: {module}"
        for path in files
        for module in imported_at_load(ast.parse(path.read_text(encoding="utf-8")))
        if any(module == root or module.startswith(f"{root}.") for root in NEEDS_SCIPY)
    ]

    assert found == []
