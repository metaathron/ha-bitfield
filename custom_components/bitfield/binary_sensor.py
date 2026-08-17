"""Binary sensors generated from the bits of an integer source entity."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BitfieldConfigEntry
from .const import (
    ATTR_BIT,
    ATTR_BITS,
    ATTR_INVERTED,
    ATTR_LOGIC,
    ATTR_RAW_VALUE,
    ATTR_SOURCE,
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
    LOGIC_ALL,
    LOGIC_ANY,
)
from .coordinator import BitfieldRuntime

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BitfieldConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one entity per configured bit and per configured group."""
    runtime = entry.runtime_data
    bits: list[dict[str, Any]] = entry.options.get(CONF_BITS, [])
    groups: list[dict[str, Any]] = entry.options.get(CONF_GROUPS, [])

    by_id = {bit[CONF_ID]: bit for bit in bits}

    entities: list[BitfieldBaseBinarySensor] = [
        BitfieldBitBinarySensor(entry, bit, runtime)
        for bit in bits
        if bit.get(CONF_CREATE_ENTITY, True)
    ]
    entities.extend(
        BitfieldGroupBinarySensor(entry, group, runtime, by_id) for group in groups
    )

    async_add_entities(entities)


class BitfieldBaseBinarySensor(BinarySensorEntity):
    """Common wiring for bit and group entities."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: BitfieldConfigEntry,
        config: dict[str, Any],
        runtime: BitfieldRuntime,
    ) -> None:
        """Initialise the entity."""
        self._runtime = runtime
        # The id is generated once and never changes, so editing the index or
        # the name keeps the entity — and its history — intact.
        self._attr_unique_id = f"{entry.entry_id}_{config[CONF_ID]}"
        self._attr_name = config[CONF_NAME]
        self._attr_device_info = runtime.device_info
        self._invert: bool = config.get(CONF_INVERT, False)

        device_class = config.get(CONF_DEVICE_CLASS)
        if device_class:
            try:
                self._attr_device_class = BinarySensorDeviceClass(device_class)
            except ValueError:
                _LOGGER.warning(
                    "Unknown device class %s on %s, ignoring",
                    device_class,
                    self._attr_name,
                )

    async def async_added_to_hass(self) -> None:
        """Subscribe to source updates."""
        await super().async_added_to_hass()
        self.async_on_remove(self._runtime.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Return whether the source currently holds a usable integer."""
        return self._runtime.available


class BitfieldBitBinarySensor(BitfieldBaseBinarySensor):
    """A single bit of the source value."""

    def __init__(
        self,
        entry: BitfieldConfigEntry,
        config: dict[str, Any],
        runtime: BitfieldRuntime,
    ) -> None:
        """Initialise the bit entity."""
        super().__init__(entry, config, runtime)
        self._index: int = config[CONF_INDEX]

    @property
    def is_on(self) -> bool | None:
        """Return the bit value, inverted if configured."""
        raw = self._runtime.bit(self._index)
        if raw is None:
            return None
        return raw != self._invert

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose what this entity is derived from."""
        return {
            ATTR_BIT: self._index,
            ATTR_INVERTED: self._invert,
            ATTR_SOURCE: self._runtime.source_entity_id,
            ATTR_RAW_VALUE: self._runtime.value,
        }


class BitfieldGroupBinarySensor(BitfieldBaseBinarySensor):
    """Several bits combined into one entity."""

    def __init__(
        self,
        entry: BitfieldConfigEntry,
        config: dict[str, Any],
        runtime: BitfieldRuntime,
        bits_by_id: dict[str, dict[str, Any]],
    ) -> None:
        """Initialise the group entity."""
        super().__init__(entry, config, runtime)
        self._logic: str = config.get(CONF_LOGIC, LOGIC_ANY)

        # Members are stored as bit ids, so renaming or re-indexing a bit does
        # not break the group. A member that no longer exists is dropped here.
        self._members: list[tuple[int, bool]] = []
        for member_id in config.get(CONF_MEMBERS, []):
            member = bits_by_id.get(member_id)
            if member is None:
                _LOGGER.warning(
                    "Group %s references a bit that no longer exists; "
                    "edit the group to fix its member list",
                    self._attr_name,
                )
                continue
            self._members.append(
                (member[CONF_INDEX], member.get(CONF_INVERT, False))
            )

    @property
    def available(self) -> bool:
        """A group without valid members cannot say anything meaningful."""
        return bool(self._members) and self._runtime.available

    @property
    def is_on(self) -> bool | None:
        """Combine the effective values of all member bits."""
        values: list[bool] = []
        for index, member_invert in self._members:
            raw = self._runtime.bit(index)
            if raw is None:
                return None
            # A member contributes its meaning, not its raw bit: an active-low
            # bit marked as inverted already means "condition is true".
            values.append(raw != member_invert)

        if not values:
            return None

        result = all(values) if self._logic == LOGIC_ALL else any(values)
        return result != self._invert

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose what this entity is derived from."""
        return {
            ATTR_BITS: [index for index, _ in self._members],
            ATTR_LOGIC: self._logic,
            ATTR_INVERTED: self._invert,
            ATTR_SOURCE: self._runtime.source_entity_id,
            ATTR_RAW_VALUE: self._runtime.value,
        }
