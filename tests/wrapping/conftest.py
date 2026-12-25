from __future__ import annotations

import pickle

import pytest

from wrapping.body import ROUGH, Case, make_case


def _cached(request: pytest.FixtureRequest, name: str, **changes: float) -> Case:
    folder = request.config.cache.mkdir("wrap-body")
    path = folder / f"{name}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    built = make_case(**changes)
    path.write_bytes(pickle.dumps(built))
    return built


@pytest.fixture(scope="session")
def case(request: pytest.FixtureRequest) -> Case:
    """The test body and its warped target, built once and kept in the pytest cache."""
    return _cached(request, "case-v2", **ROUGH)
