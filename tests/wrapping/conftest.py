from __future__ import annotations

import pickle

import pytest

from wrapping.body import Case, make_case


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
    return _cached(request, "case-v1")


@pytest.fixture(scope="session")
def arms_down(request: pytest.FixtureRequest) -> Case:
    """The same, with the target's arms turned 35 degrees further down than the base's."""
    return _cached(request, "arms-down-35-v1", arms_down=35.0)


@pytest.fixture(scope="session")
def curled(request: pytest.FixtureRequest) -> Case:
    """The base body itself with the fingers of both hands curled 150 degrees, nothing else."""
    return _cached(request, "curled-150-v1", curl=150.0, legs=0.0, belly=0.0)


@pytest.fixture(scope="session")
def belly(request: pytest.FixtureRequest) -> Case:
    """A morph of the base: only the middle gets fuller, the rest stays where it is."""
    return _cached(request, "belly-only-v1", legs=0.0, belly=0.3)
