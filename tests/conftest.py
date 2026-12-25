"""Shared fixtures for the Bitfield tests."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.bitfield.const import (
    CONF_BITS,
    CONF_CREATE_ENTITY,
    CONF_DEVICE_CLASS,
    CONF_GROUPS,
    CONF_ID,
    CONF_INDEX,
    CONF_INVERT,
    CONF_LOGIC,
    CONF_MEMBERS,
    CONF_NAME,
    CONF_SOURCE,
    CONFIG_VERSION,
    DOMAIN,
    LOGIC_ALL,
    LOGIC_ANY,
)

SOURCE = "sensor.boiler_status"


def bit(bit_id: str, index: int, name: str, **values: Any) -> dict[str, Any]:
    """Return a stored bit."""
    return {
        CONF_ID: bit_id,
        CONF_NAME: name,
        CONF_INDEX: index,
        CONF_DEVICE_CLASS: None,
        CONF_INVERT: False,
        CONF_CREATE_ENTITY: True,
        **values,
    }


def group(group_id: str, name: str, members: list[str], logic: str) -> dict[str, Any]:
    """Return a stored group."""
    return {
        CONF_ID: group_id,
        CONF_NAME: name,
        CONF_MEMBERS: members,
        CONF_LOGIC: logic,
        CONF_DEVICE_CLASS: None,
        CONF_INVERT: False,
    }


# The pump bit is active-low: 0 means that the pump runs.
OPTIONS = {
    CONF_BITS: [
        bit("overheat", 0, "Overheating", **{CONF_DEVICE_CLASS: "heat"}),
        bit("pump", 2, "Pump", **{CONF_INVERT: True}),
        bit("spare", 3, "Spare", **{CONF_CREATE_ENTITY: False}),
    ],
    CONF_GROUPS: [
        group("any", "Any", ["overheat", "pump"], LOGIC_ANY),
        group("all", "All", ["overheat", "pump"], LOGIC_ALL),
    ],
}


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add the entry to Home Assistant and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
def entry() -> MockConfigEntry:
    """A configured entry (not yet added to hass)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Boiler",
        version=CONFIG_VERSION,
        data={CONF_SOURCE: SOURCE},
        options=OPTIONS,
    )


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load custom_components in every test."""
