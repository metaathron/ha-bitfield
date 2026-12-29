"""The Bitfield integration.

Decomposes an integer sensor into individually named binary sensors, one per
bit, plus optional groups that combine several bits into a single entity.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    EventStateChangedData,
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_BITS,
    CONF_CREATE_ENTITY,
    CONF_GROUPS,
    CONF_ID,
    CONF_SOURCE,
    DOMAIN,
)
from .coordinator import BitfieldRuntime
from .template import TEMPLATES_DIRNAME, move_legacy_templates

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

BitfieldConfigEntry = ConfigEntry[BitfieldRuntime]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Bring templates of older versions to safety."""
    directory = Path(hass.config.path(TEMPLATES_DIRNAME))
    await hass.async_add_executor_job(move_legacy_templates, directory)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: BitfieldConfigEntry) -> bool:
    """Set up Bitfield from a config entry."""
    source_entity_id: str = entry.data[CONF_SOURCE]

    runtime = BitfieldRuntime(hass, entry)
    entry.runtime_data = runtime

    @callback
    def _source_state_changed(event: Event[EventStateChangedData]) -> None:
        runtime.async_set_state(event.data["new_state"])

    entry.async_on_unload(
        async_track_state_change_event(hass, [source_entity_id], _source_state_changed)
    )

    @callback
    def _source_registry_updated(event: Event) -> None:
        """Follow the source entity when it is renamed or removed."""
        data = event.data
        action = data.get("action")

        if action == "update" and "entity_id" in data.get("changes", {}):
            new_entity_id = data["entity_id"]
            _LOGGER.debug(
                "Source entity renamed from %s to %s, updating config entry",
                data["changes"]["entity_id"],
                new_entity_id,
            )
            # Updating the entry triggers the update listener, which reloads
            # the entry and re-registers the state listener on the new id.
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_SOURCE: new_entity_id}
            )
        elif action == "remove":
            _LOGGER.warning(
                "Source entity %s was removed; all bits of %s will stay "
                "unavailable until a new source is chosen via Reconfigure",
                source_entity_id,
                entry.title,
            )

    entry.async_on_unload(
        async_track_entity_registry_updated_event(
            hass, [source_entity_id], _source_registry_updated
        )
    )

    # Seed with the current state so entities are correct before the first
    # change arrives.
    runtime.async_set_state(hass.states.get(source_entity_id))

    _async_remove_stale_entities(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Saving the options menu updates the entry; reloading is the simplest way
    # to bring the entity list in line with it.
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))

    return True


@callback
def _async_remove_stale_entities(
    hass: HomeAssistant, entry: BitfieldConfigEntry
) -> None:
    """Drop registry entries whose bit or group no longer exists.

    The unique id carries the bit or group id, which makes deciding what is
    stale a simple set difference — this also covers a bit whose "Create an
    entity" switch was turned off.
    """
    ent_reg = er.async_get(hass)

    expected = {
        f"{entry.entry_id}_{bit[CONF_ID]}"
        for bit in entry.options.get(CONF_BITS, [])
        if bit.get(CONF_CREATE_ENTITY, True)
    }
    expected.update(
        f"{entry.entry_id}_{group[CONF_ID]}"
        for group in entry.options.get(CONF_GROUPS, [])
    )

    for registry_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if registry_entry.unique_id not in expected:
            _LOGGER.debug(
                "Removing stale entity %s (%s)",
                registry_entry.entity_id,
                registry_entry.unique_id,
            )
            ent_reg.async_remove(registry_entry.entity_id)


async def _async_entry_updated(hass: HomeAssistant, entry: BitfieldConfigEntry) -> None:
    """Reload the entry after its configuration changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: BitfieldConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
