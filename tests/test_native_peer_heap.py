"""Check that authored UDP tests restore collection state, even on failure."""

import gc
import weakref

import pytest

from .test_native_applications import peer_heap


class Cycle:
    pass


def transient():
    value = Cycle()
    value.peer = value
    return weakref.ref(value)


@pytest.mark.parametrize("failure", [False, True])
def test_peer_heap_preserves_collection_and_nested_ownership(failure):
    enabled = gc.isenabled()
    limits = gc.get_threshold()
    previously_frozen = bool(gc.get_freeze_count())

    def run():
        with peer_heap():
            assert gc.get_freeze_count() > 0
            assert gc.isenabled() == enabled and gc.get_threshold() == limits
            with peer_heap():
                cycle = transient()
                gc.collect()
                assert cycle() is None
            # Exiting a nested fixture must not undo its caller's freeze.
            assert gc.get_freeze_count() > 0
            if failure:
                raise RuntimeError("interrupted peer")

    if failure:
        with pytest.raises(RuntimeError, match="interrupted peer"):
            run()
    else:
        run()
    assert bool(gc.get_freeze_count()) == previously_frozen
    assert gc.get_threshold() == limits
    assert gc.isenabled() == enabled
