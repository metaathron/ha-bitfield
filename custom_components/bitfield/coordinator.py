"""Runtime state shared by every entity of one Bitfield config entry.

A single state listener watches the source entity and pushes the decoded
integer to all bit and group entities. Entities never read the source
themselves, so the cost of an update does not grow with the number of
configured bits.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import CONF_SOURCE, DOMAIN

_LOGGER = logging.getLogger(__name__)

_INVALID_STATES = (STATE_UNKNOWN, STATE_UNAVAILABLE, "", "None")


def parse_source_state(state: State | None) -> tuple[int | None, bool]:
    """Decode a source state into an integer.

    Returns ``(value, available)``. Anything that is not an integer makes the
    whole entry unavailable rather than silently reading as zero — "all bits
    off" and "no idea" are very different things for a fault register.

    A value such as ``"12.0"`` is accepted: Home Assistant states are strings
    and an integer register often arrives with a trailing ``.0`` after passing
    through a template or a scaling step. A genuinely fractional value is not.
    """
    if state is None or state.state in _INVALID_STATES:
        return None, False

    raw = state.state
    try:
        return int(raw), True
    except (TypeError, ValueError):
        pass

    try:
        as_float = float(raw)
    except (TypeError, ValueError):
        return None, False

    if as_float.is_integer():
        return int(as_float), True
    return None, False


class BitfieldRuntime:
    """Holds the decoded source value and notifies entities about changes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise the runtime for a config entry."""
        self.hass = hass
        self.entry = entry
        self.source_entity_id: str = entry.data[CONF_SOURCE]
        self.value: int | None = None
        self.available: bool = False
        self.device_info: DeviceInfo = build_device_info(hass, entry)
        self._listeners: list[Callable[[], None]] = []
        self._negative_logged = False

    @callback
    def async_add_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Register an entity callback and return an unsubscribe function."""
        self._listeners.append(update_callback)

        @callback
        def _remove() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _remove

    @callback
    def async_set_state(self, state: State | None) -> None:
        """Decode a new source state and notify all entities."""
        value, available = parse_source_state(state)

        if value is not None and value < 0 and not self._negative_logged:
            self._negative_logged = True
            _LOGGER.info(
                "Source %s reports a negative value (%s), so it is a signed "
                "integer. Bits at or above the sign bit will always read 1 — "
                "if a bit is stuck on, check that its index is inside the real "
                "register width",
                self.source_entity_id,
                value,
            )

        if value == self.value and available == self.available:
            return

        self.value = value
        self.available = available

        for update_callback in list(self._listeners):
            update_callback()

    @callback
    def bit(self, index: int) -> bool | None:
        """Return the raw value of a single bit, or None when unavailable."""
        if not self.available or self.value is None:
            return None
        return bool((self.value >> index) & 1)


def build_device_info(hass: HomeAssistant, entry: ConfigEntry) -> DeviceInfo:
    """Build the device all generated entities are attached to.

    Since Home Assistant 2026.8 a device belongs to exactly one config entry,
    so the entities cannot be placed on the source's own device card. Instead
    an own device is created and linked back to the source device with
    ``via_device_id``, which the frontend renders as a connection.
    """
    source_entity_id: str = entry.data[CONF_SOURCE]

    fields: dict[str, Any] = {
        "identifiers": {(DOMAIN, entry.entry_id)},
        "name": entry.title,
        "entry_type": DeviceEntryType.SERVICE,
    }

    ent_reg = er.async_get(hass)
    source = ent_reg.async_get(source_entity_id)
    if source is not None and source.device_id is not None:
        source_device = dr.async_get(hass).async_get(source.device_id)
        if source_device is not None:
            # A child device cannot be linked to, its parent can.
            fields["via_device_id"] = (
                getattr(source_device, "parent_device_id", None) or source_device.id
            )

    return DeviceInfo(**fields)


def default_title(hass: HomeAssistant, source_entity_id: str) -> str:
    """Derive an entry title from the source entity's friendly name."""
    state = hass.states.get(source_entity_id)
    if state is not None:
        friendly_name = state.attributes.get("friendly_name")
        if friendly_name:
            return str(friendly_name)

    ent_reg = er.async_get(hass)
    source = ent_reg.async_get(source_entity_id)
    if source is not None:
        if source.name:
            return source.name
        if source.original_name:
            return source.original_name

    return source_entity_id
