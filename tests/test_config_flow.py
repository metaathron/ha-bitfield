"""Tests for the config and options flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.bitfield.config_flow import _template_filename
from custom_components.bitfield.const import (
    CONF_BITS,
    CONF_CREATE_ENTITY,
    CONF_FILENAME,
    CONF_GROUPS,
    CONF_ID,
    CONF_INDEX,
    CONF_INVERT,
    CONF_LOGIC,
    CONF_MEMBERS,
    CONF_MODE,
    CONF_NAME,
    CONF_SOURCE,
    CONF_TARGET,
    CONF_TEMPLATE,
    DOMAIN,
    LOGIC_ANY,
    MODE_MERGE,
)

from .conftest import SOURCE

SETUP = "custom_components.bitfield.async_setup_entry"


def _bit_input(name: str, index: int) -> dict[str, Any]:
    return {
        CONF_NAME: name,
        CONF_INDEX: index,
        CONF_INVERT: False,
        CONF_CREATE_ENTITY: True,
    }


async def _start_flow(hass: HomeAssistant, source: str = SOURCE) -> str:
    """Pick the source and stop at the menu."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SOURCE: source, CONF_NAME: "Boiler"}
    )
    assert result["type"] is FlowResultType.MENU
    return result["flow_id"]


async def _choose(manager: Any, flow_id: str, step: str) -> ConfigFlowResult:
    return await manager.async_configure(flow_id, {"next_step_id": step})


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    """The source, a bit and a group are created in one go."""
    flow = hass.config_entries.flow
    flow_id = await _start_flow(hass)

    result = await _choose(flow, flow_id, "add_bit")
    assert result["step_id"] == "add_bit"
    result = await flow.async_configure(flow_id, _bit_input(" Overheating ", 0))
    assert result["type"] is FlowResultType.MENU
    assert result["description_placeholders"] == {"bits": "1", "groups": "0"}

    result = await _choose(flow, flow_id, "add_group")
    member = result["data_schema"].schema[CONF_MEMBERS].config["options"][0]["value"]
    await flow.async_configure(
        flow_id,
        {
            CONF_NAME: "Fault",
            CONF_MEMBERS: [member],
            CONF_LOGIC: LOGIC_ANY,
            CONF_INVERT: False,
        },
    )
    with patch(SETUP, return_value=True):
        result = await _choose(flow, flow_id, "finish")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Boiler"
    assert result["data"] == {CONF_SOURCE: SOURCE}
    (bit,), (group,) = result["options"][CONF_BITS], result["options"][CONF_GROUPS]
    assert (bit[CONF_NAME], bit[CONF_INDEX]) == ("Overheating", 0)
    assert group[CONF_MEMBERS] == [bit[CONF_ID]]


async def test_user_flow_rejects_duplicate(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """One source cannot be decoded by two entries."""
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SOURCE: SOURCE}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_SOURCE: "source_in_use"}


async def test_bit_errors_and_recovery(hass: HomeAssistant) -> None:
    """Invalid bits are explained on the form and can be corrected."""
    flow = hass.config_entries.flow
    flow_id = await _start_flow(hass)
    await _choose(flow, flow_id, "add_bit")
    result = await flow.async_configure(flow_id, _bit_input(" ", 0))
    assert result["errors"] == {CONF_NAME: "name_required"}
    await flow.async_configure(flow_id, _bit_input("First", 0))

    await _choose(flow, flow_id, "add_bit")
    result = await flow.async_configure(flow_id, _bit_input("Second", 0))
    assert result["errors"] == {CONF_INDEX: "index_in_use"}
    result = await flow.async_configure(flow_id, _bit_input("Second", 1))
    assert result["type"] is FlowResultType.MENU


async def test_group_needs_bits(hass: HomeAssistant) -> None:
    """A group cannot be added before the first bit."""
    flow_id = await _start_flow(hass)
    result = await _choose(hass.config_entries.flow, flow_id, "add_group")
    assert result["step_id"] == "no_bits"


async def test_import_template(hass: HomeAssistant) -> None:
    """The bundled example can be imported."""
    flow = hass.config_entries.flow
    flow_id = await _start_flow(hass)
    result = await _choose(flow, flow_id, "import_template")
    assert result["step_id"] == "import_template"
    result = await flow.async_configure(
        flow_id, {CONF_TEMPLATE: "examples/example.yaml", CONF_MODE: MODE_MERGE}
    )
    assert result["step_id"] == "imported"
    result = await flow.async_configure(flow_id, {})
    assert result["type"] is FlowResultType.MENU
    assert result["description_placeholders"]["bits"] != "0"


async def test_template_survives_an_update(
    hass: HomeAssistant, entry: MockConfigEntry, tmp_path: Path
) -> None:
    """Exported templates are kept outside the integration and offered again."""
    hass.config.config_dir = str(tmp_path)
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    flow_id = (await options.async_init(entry.entry_id))["flow_id"]
    await _choose(options, flow_id, "export_template")
    result = await options.async_configure(flow_id, {CONF_FILENAME: "example"})
    assert result["step_id"] == "exported"
    assert (tmp_path / "bitfield_templates" / "example.yaml").is_file()

    # Same name as the shipped example, both can be told apart.
    flow = hass.config_entries.flow
    flow_id = await _start_flow(hass, "sensor.second_boiler")
    result = await _choose(flow, flow_id, "import_template")
    offered = result["data_schema"].schema[CONF_TEMPLATE].config["options"]
    assert [option["label"] for option in offered] == ["example", "examples/example"]
    await flow.async_configure(
        flow_id, {CONF_TEMPLATE: "example.yaml", CONF_MODE: MODE_MERGE}
    )
    result = await flow.async_configure(flow_id, {})
    assert result["description_placeholders"] == {"bits": "3", "groups": "2"}


async def test_deleted_template_is_reported(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """A template deleted while the form is open does not break the flow."""
    hass.config.config_dir = str(tmp_path)
    template = tmp_path / "bitfield_templates" / "gone.yaml"
    template.parent.mkdir()
    template.write_text("bits: [{index: 0, name: A}]")
    flow = hass.config_entries.flow
    flow_id = await _start_flow(hass)
    await _choose(flow, flow_id, "import_template")
    template.unlink()
    result = await flow.async_configure(
        flow_id, {CONF_TEMPLATE: "gone.yaml", CONF_MODE: MODE_MERGE}
    )
    assert result["errors"] == {"base": "template_not_found"}


async def test_reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The source can be changed and the bits stay."""
    entry.add_to_hass(hass)
    options = dict(entry.options)
    result = await entry.start_reconfigure_flow(hass)
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SOURCE: "sensor.other", CONF_NAME: "Other"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert (entry.title, entry.data) == ("Other", {CONF_SOURCE: "sensor.other"})
    assert entry.options == options


async def test_options_flow_removes_bit(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """A removed bit also disappears from the groups that used it."""
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    flow_id = (await options.async_init(entry.entry_id))["flow_id"]

    await _choose(options, flow_id, "remove")
    await options.async_configure(flow_id, {CONF_TARGET: ["bit:pump"]})
    result = await _choose(options, flow_id, "finish")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [bit[CONF_ID] for bit in entry.options[CONF_BITS]] == ["overheat", "spare"]
    assert [group[CONF_MEMBERS] for group in entry.options[CONF_GROUPS]] == [
        ["overheat"],
        ["overheat"],
    ]


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        ("", "boiler.yaml"),
        ("My Boiler.yml", "my_boiler.yaml"),
        ("../../secrets.yaml", "secrets.yaml"),
        ("..\\..\\secrets", "secrets.yaml"),
    ],
)
def test_template_filename_stays_in_directory(requested: str, expected: str) -> None:
    """User input cannot point outside the templates directory."""
    assert _template_filename(requested, "Boiler") == expected
