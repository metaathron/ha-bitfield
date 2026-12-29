"""Tests for reading, writing and applying templates."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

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
    EXAMPLES_DIRECTORY,
    TemplateError,
    apply_template,
    dump_template,
    list_template_files,
    move_legacy_templates,
    parse_template,
    read_template_file,
    template_from_options,
    write_template_file,
)

from .conftest import OPTIONS

BITS, GROUPS = OPTIONS[CONF_BITS], OPTIONS[CONF_GROUPS]


def test_bundled_templates_are_valid() -> None:
    """Every template shipped with the integration can be used."""
    files = list_template_files(EXAMPLES_DIRECTORY)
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


@pytest.fixture
def legacy(tmp_path: Path):
    """The directory older versions kept the templates in."""
    directory = tmp_path / "integration" / "templates"
    directory.mkdir(parents=True)
    with patch("custom_components.bitfield.template.LEGACY_DIRECTORY", directory):
        yield directory


def test_legacy_templates_are_moved(legacy: Path, tmp_path: Path) -> None:
    """The user's files are kept, the shipped ones go."""
    target = tmp_path / "bitfield_templates"
    target.mkdir()
    (target / "boiler.yaml").write_text("newer")
    (legacy / "boiler.yaml").write_text("older")
    (legacy / "example.yaml").write_text("edited by the user")
    (legacy / "README.md").write_text("shipped")

    moved = move_legacy_templates(target)

    assert [path.name for path in moved] == ["boiler_2.yaml", "example.yaml"]
    assert (target / "boiler.yaml").read_text() == "newer"
    assert (target / "boiler_2.yaml").read_text() == "older"
    assert (target / "example.yaml").read_text() == "edited by the user"
    assert not legacy.exists()
    assert move_legacy_templates(target) == []


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_shipped_example_is_not_moved(
    legacy: Path, tmp_path: Path, newline: bytes
) -> None:
    """An untouched example is not mistaken for a template of the user."""
    example = b"name: Example\n"
    (legacy / "example.yaml").write_bytes(example.replace(b"\n", newline))
    digest = "custom_components.bitfield.template.LEGACY_EXAMPLE_SHA256"
    with patch(digest, sha256(example).hexdigest()):
        assert move_legacy_templates(tmp_path / "new") == []
    assert not legacy.exists()
    assert not (tmp_path / "new").exists()


def test_failed_move_is_logged(
    legacy: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A template that cannot be moved is not lost."""
    (legacy / "boiler.yaml").write_text("mine")
    with patch("shutil.move", side_effect=PermissionError("denied")):
        assert move_legacy_templates(tmp_path / "new") == []
    assert "denied" in caplog.text
    assert (legacy / "boiler.yaml").read_text() == "mine"


def test_other_files_in_the_legacy_directory_are_kept(
    legacy: Path, tmp_path: Path
) -> None:
    """What is not a template is left alone."""
    (legacy / "notes.txt").write_text("mine")
    assert move_legacy_templates(tmp_path / "new") == []
    assert (legacy / "notes.txt").read_text() == "mine"
