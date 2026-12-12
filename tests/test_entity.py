"""Verify that a failed state write does not disable entity updates."""

from unittest.mock import Mock

import pytest
from custom_components.homeconnect_local_auto.entity import HCEntity


async def test_callback_recovers_after_state_write_error() -> None:
    """A later callback can write state after the first write raises."""
    entity = object.__new__(HCEntity)
    write_state = Mock(side_effect=[RuntimeError("state write failed"), None])
    entity.async_write_ha_state = write_state

    with pytest.raises(RuntimeError, match="state write failed"):
        await entity.callback(Mock())
    assert not entity._has_callback

    await entity.callback(Mock())
    assert write_state.call_count == 2
    assert not entity._has_callback
