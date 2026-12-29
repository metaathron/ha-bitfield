"""Reading, writing and applying bitfield templates.

A template describes one register: which bits it has, what they mean, and which
groups combine them. It is plain YAML so it can be edited by hand, shared, and
reviewed in a pull request.

The file format is a published contract and deliberately does not mirror the
stored options. Groups reference bits by **index**, never by id — those are
generated at runtime and mean nothing outside one installation.

Everything here works on plain lists of dictionaries, the same shape that ends
up in the config entry options, so the options flow can apply a template to its
working copy without touching Home Assistant at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import logging
from pathlib import Path
import shutil
from typing import Any
from uuid import uuid4

import yaml

from .const import (
    CONF_CREATE_ENTITY,
    CONF_DEVICE_CLASS,
    CONF_ID,
    CONF_INDEX,
    CONF_INVERT,
    CONF_LOGIC,
    CONF_MEMBERS,
    CONF_NAME,
    DEVICE_CLASS_OPTIONS,
    LOGIC_ANY,
    LOGIC_OPTIONS,
    MAX_BIT_INDEX,
    MODE_REPLACE,
)

_LOGGER = logging.getLogger(__name__)

TEMPLATE_VERSION = 1
# The user's templates, in the Home Assistant configuration directory. Updates
# replace the integration's own directory, so nothing of the user may live there.
TEMPLATES_DIRNAME = "bitfield_templates"
# Shipped with the integration, read-only.
EXAMPLES_DIRECTORY = Path(__file__).parent / "examples"
# Where templates were kept up to 1.1.0. hacs.json lists it as persistent, so it
# survives the update that brings this version.
LEGACY_DIRECTORY = Path(__file__).parent / "templates"
# example.yaml as it was shipped in that directory, never changed until then.
LEGACY_EXAMPLE_SHA256 = (
    "e70e3f370dfaba769ce9d1a4795f9dfed09b4d400e554515a70885a234ab4789"
)
TEMPLATE_SUFFIXES = (".yaml", ".yml")

# YAML keys
KEY_NAME = "name"
KEY_VERSION = "version"
KEY_BITS = "bits"
KEY_GROUPS = "groups"
KEY_INDEX = "index"
KEY_DEVICE_CLASS = "device_class"
KEY_INVERT = "invert"
KEY_ENTITY = "entity"
KEY_LOGIC = "logic"


def new_id() -> str:
    """Return a fresh id for a bit or a group.

    Short on purpose: it shows up in every unique id, and it only has to be
    unique inside one config entry.
    """
    return uuid4().hex[:12]


class TemplateError(Exception):
    """Raised when a template cannot be read or used.

    Carries a translation key so the flow can tell the failures apart — a
    missing file, an unreadable file and a file whose contents are wrong all
    need different advice — plus a message naming the exact problem.
    """

    def __init__(self, message: str, code: str = "template_invalid") -> None:
        """Store a message meant to be shown to the user as-is."""
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(slots=True)
class TemplateBit:
    """One named bit in a template."""

    index: int
    name: str
    device_class: str | None = None
    invert: bool = False
    entity: bool = True


@dataclass(slots=True)
class TemplateGroup:
    """One group of bits in a template."""

    name: str
    bits: list[int]
    logic: str = LOGIC_ANY
    device_class: str | None = None
    invert: bool = False


@dataclass(slots=True)
class BitfieldTemplate:
    """A whole register description."""

    name: str
    bits: list[TemplateBit] = field(default_factory=list)
    groups: list[TemplateGroup] = field(default_factory=list)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


def _validate_device_class(value: Any, where: str) -> str | None:
    """Return a valid device class or None, rejecting anything unknown."""
    if value is None or value == "":
        return None
    text = str(value)
    if text not in DEVICE_CLASS_OPTIONS:
        raise TemplateError(f"{where}: unknown device_class '{text}'")
    return text


def parse_template(content: str, fallback_name: str) -> BitfieldTemplate:
    """Parse and validate a template.

    Every failure raises TemplateError with a sentence naming the offending
    entry, so the flow can show why the file was rejected instead of a stack
    trace.
    """
    try:
        raw = yaml.safe_load(content)
    except yaml.YAMLError as err:
        raise TemplateError(f"not valid YAML: {err}") from err

    if not isinstance(raw, dict):
        raise TemplateError("the file must contain a mapping at the top level")

    version = raw.get(KEY_VERSION, TEMPLATE_VERSION)
    if version != TEMPLATE_VERSION:
        raise TemplateError(
            f"unsupported template version {version!r}, expected {TEMPLATE_VERSION}"
        )

    name = str(raw.get(KEY_NAME) or fallback_name).strip() or fallback_name

    raw_bits = raw.get(KEY_BITS)
    if not isinstance(raw_bits, list) or not raw_bits:
        raise TemplateError("'bits' must be a non-empty list")

    bits: list[TemplateBit] = []
    seen_indexes: set[int] = set()

    for position, item in enumerate(raw_bits, start=1):
        if not isinstance(item, dict):
            raise TemplateError(f"bit #{position} is not a mapping")

        if KEY_INDEX not in item:
            raise TemplateError(f"bit #{position} has no 'index'")
        try:
            index = int(item[KEY_INDEX])
        except (TypeError, ValueError):
            raise TemplateError(f"bit #{position} has a non-numeric 'index'") from None

        if not 0 <= index <= MAX_BIT_INDEX:
            raise TemplateError(
                f"bit index {index} is outside the range 0-{MAX_BIT_INDEX}"
            )
        if index in seen_indexes:
            raise TemplateError(f"bit index {index} is defined more than once")
        seen_indexes.add(index)

        bit_name = str(item.get(KEY_NAME) or "").strip()
        if not bit_name:
            raise TemplateError(f"bit {index} has no name")

        bits.append(
            TemplateBit(
                index=index,
                name=bit_name,
                device_class=_validate_device_class(
                    item.get(KEY_DEVICE_CLASS), f"bit {index}"
                ),
                invert=bool(item.get(KEY_INVERT, False)),
                entity=bool(item.get(KEY_ENTITY, True)),
            )
        )

    groups: list[TemplateGroup] = []
    raw_groups = raw.get(KEY_GROUPS) or []
    if not isinstance(raw_groups, list):
        raise TemplateError("'groups' must be a list")

    seen_group_names: set[str] = set()

    for position, item in enumerate(raw_groups, start=1):
        if not isinstance(item, dict):
            raise TemplateError(f"group #{position} is not a mapping")

        group_name = str(item.get(KEY_NAME) or "").strip()
        if not group_name:
            raise TemplateError(f"group #{position} has no name")
        if group_name.casefold() in seen_group_names:
            raise TemplateError(f"group '{group_name}' is defined more than once")
        seen_group_names.add(group_name.casefold())

        member_indexes = item.get(KEY_BITS)
        if not isinstance(member_indexes, list) or not member_indexes:
            raise TemplateError(f"group '{group_name}' has no 'bits'")

        members: list[int] = []
        for member in member_indexes:
            try:
                member_index = int(member)
            except (TypeError, ValueError):
                raise TemplateError(
                    f"group '{group_name}' lists a non-numeric bit"
                ) from None
            if member_index not in seen_indexes:
                # A template has to stand on its own, otherwise applying it to
                # a different register silently produces a half-wired group.
                raise TemplateError(
                    f"group '{group_name}' references bit {member_index}, "
                    "which the template does not define"
                )
            members.append(member_index)

        logic = str(item.get(KEY_LOGIC, LOGIC_ANY))
        if logic not in LOGIC_OPTIONS:
            raise TemplateError(
                f"group '{group_name}': unknown logic '{logic}', "
                f"expected one of {', '.join(LOGIC_OPTIONS)}"
            )

        groups.append(
            TemplateGroup(
                name=group_name,
                bits=members,
                logic=logic,
                device_class=_validate_device_class(
                    item.get(KEY_DEVICE_CLASS), f"group '{group_name}'"
                ),
                invert=bool(item.get(KEY_INVERT, False)),
            )
        )

    return BitfieldTemplate(name=name, bits=bits, groups=groups)


# --------------------------------------------------------------------------
# Serialising
# --------------------------------------------------------------------------


def dump_template(template: BitfieldTemplate) -> str:
    """Render a template as YAML, omitting everything left at its default."""
    document: dict[str, Any] = {
        KEY_NAME: template.name,
        KEY_VERSION: TEMPLATE_VERSION,
        KEY_BITS: [],
    }

    for bit in sorted(template.bits, key=lambda item: item.index):
        entry: dict[str, Any] = {KEY_INDEX: bit.index, KEY_NAME: bit.name}
        if bit.device_class:
            entry[KEY_DEVICE_CLASS] = bit.device_class
        if bit.invert:
            entry[KEY_INVERT] = True
        if not bit.entity:
            entry[KEY_ENTITY] = False
        document[KEY_BITS].append(entry)

    if template.groups:
        document[KEY_GROUPS] = []
        for group in template.groups:
            entry = {KEY_NAME: group.name, KEY_BITS: sorted(group.bits)}
            if group.logic != LOGIC_ANY:
                entry[KEY_LOGIC] = group.logic
            if group.device_class:
                entry[KEY_DEVICE_CLASS] = group.device_class
            if group.invert:
                entry[KEY_INVERT] = True
            document[KEY_GROUPS].append(entry)

    body = yaml.safe_dump(
        document, sort_keys=False, allow_unicode=True, default_flow_style=False
    )
    return (
        "# Bitfield template — https://github.com/metaathron/ha-bitfield\n"
        "# Bits are counted from the least significant bit, so bit 0 is the\n"
        "# rightmost one. Groups reference bits by index.\n"
        f"{body}"
    )


def template_from_options(
    name: str, bits: list[dict[str, Any]], groups: list[dict[str, Any]]
) -> BitfieldTemplate:
    """Describe a configuration as a template."""
    id_to_index = {bit[CONF_ID]: bit[CONF_INDEX] for bit in bits}

    template_bits = [
        TemplateBit(
            index=bit[CONF_INDEX],
            name=bit[CONF_NAME],
            device_class=bit.get(CONF_DEVICE_CLASS),
            invert=bool(bit.get(CONF_INVERT, False)),
            entity=bool(bit.get(CONF_CREATE_ENTITY, True)),
        )
        for bit in bits
    ]

    template_groups: list[TemplateGroup] = []
    for group in groups:
        members = [
            id_to_index[member]
            for member in group.get(CONF_MEMBERS, [])
            if member in id_to_index
        ]
        if not members:
            continue
        template_groups.append(
            TemplateGroup(
                name=group[CONF_NAME],
                bits=members,
                logic=group.get(CONF_LOGIC, LOGIC_ANY),
                device_class=group.get(CONF_DEVICE_CLASS),
                invert=bool(group.get(CONF_INVERT, False)),
            )
        )

    return BitfieldTemplate(name=name, bits=template_bits, groups=template_groups)


# --------------------------------------------------------------------------
# Files — all blocking, call from an executor
# --------------------------------------------------------------------------


def list_template_files(directory: Path) -> list[Path]:
    """Return every template file in a directory, sorted by name."""
    if not directory.is_dir():
        return []
    return sorted(
        (
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix.lower() in TEMPLATE_SUFFIXES
        ),
        key=lambda path: path.name.casefold(),
    )


def read_template_file(path: Path) -> BitfieldTemplate:
    """Read and validate one template file.

    Each failure gets its own code, because the fix differs: a missing file
    means the list is stale, an unreadable one means permissions, and invalid
    contents mean the YAML needs editing.
    """
    if not path.is_file():
        raise TemplateError(
            f"{path.name} is no longer in {path.parent}", code="template_not_found"
        )

    try:
        content = path.read_text(encoding="utf-8")
    except PermissionError as err:
        raise TemplateError(
            f"{path.name} cannot be read: {err.strerror}", code="template_unreadable"
        ) from err
    except UnicodeDecodeError as err:
        raise TemplateError(
            f"{path.name} is not UTF-8 text: {err.reason}", code="template_unreadable"
        ) from err
    except OSError as err:
        raise TemplateError(
            f"{path.name} cannot be read: {err.strerror or err}",
            code="template_unreadable",
        ) from err

    return parse_template(content, fallback_name=path.stem)


def write_template_file(path: Path, content: str) -> None:
    """Write a template file, creating the directory if needed.

    Raises TemplateError so the caller has one exception type to handle, with
    a code that says whether this is a permission problem or something else.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except PermissionError as err:
        raise TemplateError(
            f"{path} is not writable: {err.strerror}", code="write_denied"
        ) from err
    except OSError as err:
        raise TemplateError(
            f"{path} could not be written: {err.strerror or err}", code="write_failed"
        ) from err


def _is_shipped(path: Path) -> bool:
    """Return whether a file in the legacy directory came with the integration."""
    if path.name == "README.md":
        return True
    if path.name != "example.yaml":
        return False
    content = path.read_bytes().replace(b"\r\n", b"\n")
    return sha256(content).hexdigest() == LEGACY_EXAMPLE_SHA256


def _free_path(directory: Path, name: str) -> Path:
    """Return a path in the directory that does not overwrite anything."""
    path = directory / name
    number = 2
    while path.exists():
        path = directory / f"{Path(name).stem}_{number}{Path(name).suffix}"
        number += 1
    return path


def move_legacy_templates(directory: Path) -> list[Path]:
    """Move the user's templates out of the integration's own directory.

    Returns where they went. What cannot be moved stays where it is and is
    tried again next time.
    """
    moved: list[Path] = []
    try:
        _move_legacy_templates(directory, moved)
    except OSError as err:
        _LOGGER.warning(
            "Cannot move templates from %s to %s: %s", LEGACY_DIRECTORY, directory, err
        )
    if moved:
        _LOGGER.info("Moved %d template(s) to %s", len(moved), directory)
    return moved


def _move_legacy_templates(directory: Path, moved: list[Path]) -> None:
    if not LEGACY_DIRECTORY.is_dir():
        return

    for path in list_template_files(LEGACY_DIRECTORY):
        if _is_shipped(path):
            continue
        directory.mkdir(parents=True, exist_ok=True)
        target = _free_path(directory, path.name)
        shutil.move(path, target)
        moved.append(target)

    # Only what was shipped may be left now. Anything else is not ours to delete.
    rest = list(LEGACY_DIRECTORY.iterdir())
    if all(path.is_file() and _is_shipped(path) for path in rest):
        shutil.rmtree(LEGACY_DIRECTORY)


# --------------------------------------------------------------------------
# Applying
# --------------------------------------------------------------------------


def apply_template(
    bits: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    template: BitfieldTemplate,
    mode: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int]:
    """Apply a template to a configuration.

    Returns the new bits, the new groups, how many were created and how many
    were skipped. In merge mode a bit whose index is already taken, and a group
    whose name already exists, are left alone — applying a template twice is
    harmless. In replace mode everything existing is dropped first.
    """
    if mode == MODE_REPLACE:
        bits = []
        groups = []
    else:
        bits = [dict(bit) for bit in bits]
        groups = [dict(group) for group in groups]

    # Existing bits count as members, so a group from the template can wire
    # itself to bits that were already there.
    index_to_id = {bit[CONF_INDEX]: bit[CONF_ID] for bit in bits}
    group_names = {group[CONF_NAME].casefold() for group in groups}

    created = 0
    skipped = 0

    for bit in template.bits:
        if bit.index in index_to_id:
            skipped += 1
            continue
        bit_id = new_id()
        bits.append(
            {
                CONF_ID: bit_id,
                CONF_NAME: bit.name,
                CONF_INDEX: bit.index,
                CONF_DEVICE_CLASS: bit.device_class,
                CONF_INVERT: bit.invert,
                CONF_CREATE_ENTITY: bit.entity,
            }
        )
        index_to_id[bit.index] = bit_id
        created += 1

    for group in template.groups:
        if group.name.casefold() in group_names:
            skipped += 1
            continue
        members = [index_to_id[index] for index in group.bits if index in index_to_id]
        if not members:
            _LOGGER.warning(
                "Skipping group %s from template %s: none of its bits exist",
                group.name,
                template.name,
            )
            skipped += 1
            continue
        groups.append(
            {
                CONF_ID: new_id(),
                CONF_NAME: group.name,
                CONF_MEMBERS: members,
                CONF_LOGIC: group.logic,
                CONF_DEVICE_CLASS: group.device_class,
                CONF_INVERT: group.invert,
            }
        )
        group_names.add(group.name.casefold())
        created += 1

    return bits, groups, created, skipped
