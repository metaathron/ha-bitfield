"""Tests of the diagnostics."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.bitfield.diagnostics import async_get_config_entry_diagnostics

from .conftest import SOURCE, setup_entry

PRIVATE = (SOURCE, "Overheating", "Pump")


async def test_diagnostics(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Diagnostics are attached to public issues, so nothing private may leak."""
    await setup_entry(hass, entry)
    hass.states.async_set(SOURCE, "5")
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diagnostics)
    for private in PRIVATE:
        assert private not in text
    assert diagnostics["source"] == {"available": True, "value": 5}
    assert diagnostics["entry"]["options"]["bits"][0]["index"] == 0
