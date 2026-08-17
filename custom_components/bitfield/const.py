"""Constants for the Bitfield integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "bitfield"

CONFIG_VERSION: Final = 2

# Config entry data
CONF_SOURCE: Final = "source"
CONF_NAME: Final = "name"

# Config entry options. Bits and groups are plain lists of dictionaries, each
# carrying an "id" that is generated once and never changes — that is what ties
# an entity to its definition, so editing an index or a name keeps the entity
# and its history.
CONF_BITS: Final = "bits"
CONF_GROUPS: Final = "groups"
CONF_ID: Final = "id"

# Bit
CONF_INDEX: Final = "index"
CONF_DEVICE_CLASS: Final = "device_class"
CONF_INVERT: Final = "invert"
CONF_CREATE_ENTITY: Final = "create_entity"

# Group
CONF_MEMBERS: Final = "members"
CONF_LOGIC: Final = "logic"

LOGIC_ANY: Final = "any"
LOGIC_ALL: Final = "all"
LOGIC_OPTIONS: Final = [LOGIC_ANY, LOGIC_ALL]

# Options flow
CONF_TARGET: Final = "target"
CONF_TEMPLATE: Final = "template"
CONF_MODE: Final = "mode"
CONF_FILENAME: Final = "filename"

MODE_MERGE: Final = "merge"
MODE_REPLACE: Final = "replace"
MODE_OPTIONS: Final = [MODE_MERGE, MODE_REPLACE]

# Prefixes used to tell bits and groups apart in the single "Edit" and
# "Remove" pickers, which list both.
PREFIX_BIT: Final = "bit:"
PREFIX_GROUP: Final = "group:"

# Python integers are arbitrary precision, so there is no hard technical limit.
# 64 covers every register width anyone realistically decomposes by hand.
MAX_BIT_INDEX: Final = 63

# Attributes exposed on the generated entities.
ATTR_BIT: Final = "bit"
ATTR_BITS: Final = "bits"
ATTR_LOGIC: Final = "logic"
ATTR_INVERTED: Final = "inverted"
ATTR_SOURCE: Final = "source"
ATTR_RAW_VALUE: Final = "raw_value"

# Domains that can plausibly hold an integer worth decomposing.
SOURCE_DOMAINS: Final = ["sensor", "input_number", "number"]

# binary_sensor device classes offered in the config flow.
DEVICE_CLASS_OPTIONS: Final = [
    "battery",
    "battery_charging",
    "carbon_monoxide",
    "cold",
    "connectivity",
    "door",
    "garage_door",
    "gas",
    "heat",
    "light",
    "lock",
    "moisture",
    "motion",
    "moving",
    "occupancy",
    "opening",
    "plug",
    "power",
    "presence",
    "problem",
    "running",
    "safety",
    "smoke",
    "sound",
    "tamper",
    "update",
    "vibration",
    "window",
]
