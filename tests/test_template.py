"""Tests for reading, writing and applying templates."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.bitfield.const import (
    CONF_BITS,
    CONF_GROUPS,
    CONF_INDEX,
    CONF_MEMBERS,
    CONF_NAME,
    MODE_MERGE,
    MODE_REPLACE,
)
from custom_components.bitfield.template import (
    TemplateError,
    apply_template,
    dump_template,
    list_template_files,
    parse_template,
    read_template_file,
    template_from_options,
    write_template_file,
)

from .conftest import OPTIONS

BITS, GROUPS = OPTIONS[CONF_BITS], OPTIONS[CONF_GROUPS]


def test_bundled_templates_are_valid() -> None:
    """Every template shipped with the integration can be used."""
    files = list_template_files()
    assert files
    for path in files:
        assert read_template_file(path).bits


def test_round_trip(tmp_path: Path) -> None:
    """An exported configuration reads back the same."""
    template = template_from_options("Boiler", BITS, GROUPS)
    path = tmp_path / "new" / "boiler.yaml"
    write_template_file(path, dump_template(template))
    assert read_template_file(path) == template


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[", "not valid YAML"),
        ("- 1", "mapping"),
        ("version: 2\nbits: [{index: 0, name: A}]", "version"),
        ("bits: []", "non-empty"),
        ("bits: [{name: A}]", "no 'index'"),
        ("bits: [{index: x, name: A}]", "non-numeric"),
        ("bits: [{index: 64, name: A}]", "outside the range"),
        ("bits: [{index: 0, name: A}, {index: 0, name: B}]", "more than once"),
        ("bits: [{index: 0}]", "no name"),
        ("bits: [{index: 0, name: A, device_class: x}]", "device_class"),
        ("bits: [{index: 0, name: A}]\ngroups: [{name: G, bits: [1]}]", "bit 1"),
        (
            "bits: [{index: 0, name: A}]\ngroups: [{name: G, bits: [0], logic: x}]",
            "logic",
        ),
    ],
)
def test_invalid_templates_are_explained(content: str, message: str) -> None:
    """The error names the problem."""
    with pytest.raises(TemplateError, match=message) as err:
        parse_template(content, "fallback")
    assert err.value.code == "template_invalid"


def test_missing_file(tmp_path: Path) -> None:
    """A file that disappeared has its own error."""
    with pytest.raises(TemplateError) as err:
        read_template_file(tmp_path / "gone.yaml")
    assert err.value.code == "template_not_found"


def test_merge_twice_is_harmless() -> None:
    """Applying a template again changes nothing."""
    template = template_from_options("Boiler", BITS, GROUPS)
    bits, groups, created, skipped = apply_template([], [], template, MODE_MERGE)
    assert (created, skipped) == (5, 0)
    again = apply_template(bits, groups, template, MODE_MERGE)
    assert again == (bits, groups, 0, 5)


def test_replace_drops_existing_bits() -> None:
    """Replace leaves only what the template defines."""
    template = parse_template(
        "bits: [{index: 7, name: New}]\ngroups: [{name: G, bits: [7]}]", "x"
    )
    bits, groups, created, skipped = apply_template(
        BITS, GROUPS, template, MODE_REPLACE
    )
    assert [(bit[CONF_INDEX], bit[CONF_NAME]) for bit in bits] == [(7, "New")]
    assert groups[0][CONF_MEMBERS] == [bits[0]["id"]]
    assert (created, skipped) == (2, 0)
