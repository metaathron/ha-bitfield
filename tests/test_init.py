"""Tests for setting up an entry and for its entities."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.bitfield.const import CONF_SOURCE, DOMAIN

from .conftest import SOURCE, setup_entry


def _states(hass: HomeAssistant) -> dict[str, str]:
    """Return the state of every generated entity."""
    prefix = "binary_sensor.boiler_"
    return {
        state.entity_id.removeprefix(prefix): state.state
        for state in hass.states.async_all("binary_sensor")
    }


async def test_setup_and_unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """An entry can be set up and unloaded."""
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(
    ("value", "overheating", "pump", "any_", "all_"),
    [
        ("0", STATE_OFF, STATE_ON, STATE_ON, STATE_OFF),
        ("1", STATE_ON, STATE_ON, STATE_ON, STATE_ON),
        ("4", STATE_OFF, STATE_OFF, STATE_OFF, STATE_OFF),
        ("5.0", STATE_ON, STATE_OFF, STATE_ON, STATE_OFF),
        ("-1", STATE_ON, STATE_OFF, STATE_ON, STATE_OFF),
    ],
)
async def test_bits_and_groups(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    value: str,
    overheating: str,
    pump: str,
    any_: str,
    all_: str,
) -> None:
    """Bits are decoded, inverted and combined; a hidden bit has no entity."""
    await setup_entry(hass, entry)
    hass.states.async_set(SOURCE, value)
    await hass.async_block_till_done()
    assert _states(hass) == {
        "overheating": overheating,
        "pump": pump,
        "any": any_,
        "all": all_,
    }


@pytest.mark.parametrize("value", ["unavailable", "unknown", "", "1.5", "error"])
async def test_unusable_source_is_not_read_as_zero(
    hass: HomeAssistant, entry: MockConfigEntry, value: str
) -> None:
    """Everything is unavailable when the source holds no whole number."""
    hass.states.async_set(SOURCE, "5")
    await setup_entry(hass, entry)
    hass.states.async_set(SOURCE, value)
    await hass.async_block_till_done()
    assert set(_states(hass).values()) == {STATE_UNAVAILABLE}


async def test_stale_entities_are_removed(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Entities of deleted and hidden bits leave the registry."""
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for bit_id in ("overheat", "spare", "deleted"):
        registry.async_get_or_create(
            "binary_sensor", DOMAIN, f"{entry.entry_id}_{bit_id}", config_entry=entry
        )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert {
        entity.unique_id.removeprefix(f"{entry.entry_id}_") for entity in entities
    } == {
        "overheat",
        "pump",
        "any",
        "all",
    }


async def test_renamed_source_is_followed(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Renaming the source entity does not break the entry."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", "test", "status", suggested_object_id="boiler_status"
    )
    await setup_entry(hass, entry)

    registry.async_update_entity(SOURCE, new_entity_id="sensor.renamed")
    await hass.async_block_till_done()
    assert entry.data[CONF_SOURCE] == "sensor.renamed"

    hass.states.async_set("sensor.renamed", "1")
    await hass.async_block_till_done()
    assert _states(hass)["overheating"] == STATE_ON


async def test_device_is_linked_to_source_device(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The device is connected through the device of the source entity."""
    boiler = MockConfigEntry(domain="test")
    boiler.add_to_hass(hass)
    source_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=boiler.entry_id, identifiers={("test", "boiler")}
    )
    er.async_get(hass).async_get_or_create(
        "sensor",
        "test",
        "status",
        suggested_object_id="boiler_status",
        config_entry=boiler,
        device_id=source_device.id,
    )
    await setup_entry(hass, entry)
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.name == "Boiler"
    assert device.via_device_id == source_device.id
