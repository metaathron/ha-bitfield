# Bitfield

Splits an integer sensor into individually named binary sensors — one per bit — and lets you
combine several bits into a single entity.

Status words, fault registers and flag bytes pack dozens of booleans into one number. Home
Assistant shows that number as `1029`, which tells you nothing. This integration turns it into
`binary_sensor.boiler_overheating` and `binary_sensor.boiler_pump_fault`.

---

## Why

The usual workaround is a template binary sensor per bit:

```yaml
template:
  - binary_sensor:
      - name: "Boiler overheating"
        state: "{{ states('sensor.boiler_status_word') | int(0) | bitwise_and(1) > 0 }}"
      - name: "Boiler pump fault"
        state: "{{ states('sensor.boiler_status_word') | int(0) | bitwise_and(4) > 0 }}"
```

That works, and it stops being fun somewhere around the fourth bit. Masks are written by hand,
`int(0)` quietly turns an unavailable source into "everything is fine", and renaming anything
means editing YAML in a dozen places.

This integration does the same thing from the UI, keeps *unavailable* distinct from *off*, and
reads the source once no matter how many bits you define.

## What it does

- One `binary_sensor` per bit, with its own name, entity type and optional inversion.
- **Only the bits you name exist.** Nothing is generated for the rest of the register.
- **Groups** combine several bits into one entity — a *Power supply problem* that is on whenever
  overvoltage, undervoltage, overcurrent or undercurrent is active. A bit can be in any number of
  groups and still have its own entity.
- **Unavailable is not off.** If the source is unavailable, unknown or not a whole number, every
  generated entity goes unavailable. A fault register that silently reads "no faults" because the
  device dropped off the bus is worse than no sensor at all.
- **Editing keeps history.** Bits are identified internally, not by their index, so fixing a typo
  in an index or renaming a bit does not orphan the entity.
- **Templates.** Export a configured register to YAML and apply it to the next identical device,
  instead of clicking through the same twenty bits again.
- **One listener per source**, regardless of how many bits and groups are configured.
- Bits and groups are managed from a menu under **Configure** — add, edit and delete, with no
  YAML. Nothing is written until you choose Finish, so importing twenty bits costs one reload.

## Requirements

- Home Assistant 2026.8 or newer
- A source entity reporting a whole number — `sensor`, `number` or `input_number`

Anything that produces an integer works: Modbus, MQTT, ESPHome, a REST sensor, a template.

<!-- ha-marketplace:exclude-start -->
## Installation

### Installation via the Home Assistant Marketplace / HACS

1. Open this repository in your Home Assistant. It is added as a custom repository if it is not in the catalog yet:

[![Open this repository in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=metaathron&repository=ha-bitfield&category=integration)

2. Install the integration and restart Home Assistant.
3. Set up the integration using the UI:

[![Add Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=bitfield)

### Manual Installation

1. Download `bitfield.zip` from the [latest release](https://github.com/metaathron/ha-bitfield/releases/latest).
2. Extract it to `custom_components/bitfield` in the configuration directory of Home Assistant.
3. Restart Home Assistant.
4. Set up the integration using the button above.
<!-- ha-marketplace:exclude-end -->

## Setup

Settings → Devices & services → Add integration → **Bitfield**

Pick the source entity. The name is optional — leave it empty and the source entity's own name is
used.

Setup then continues straight into the editor, so a new device can be described in one sitting:
pick the source, import a template or add the bits by hand, choose Finish. The entry is created at
Finish — leaving before that creates nothing.

**Configure** on the entry reopens the very same menu later:

| | |
|---|---|
| Add a bit | One bit of the register |
| Add a group | Several bits combined into one entity |
| Edit | One picker listing every bit and group |
| Remove | Multi-select; a removed bit also disappears from every group that used it |
| Import from template | Create a whole register at once |
| Export as template | Save this configuration for the next identical device |
| Finish | Save and reload |

Nothing is written until **Finish**, so a session of edits — or a twenty-bit import — costs a
single reload.

Changing which entity is decoded, or renaming the bitfield, is **Reconfigure** rather than
Configure; bits and groups are left alone.

### Adding a bit

| Field | Meaning |
|---|---|
| Name | What the bit means, e.g. *Overheating*. The device name is added automatically, so do not repeat it. |
| Bit index | Counted from the least significant bit — bit 0 is the rightmost one. |
| Entity type | The `binary_sensor` device class. Decides the icon and the on/off wording (*Problem* renders as Problem / OK, *Door* as Open / Closed). Optional. |
| Invert | For active-low bits, where 0 means the condition is true. |
| Create an entity | Turn off to define a bit purely as a building block for groups, without an entity of its own. |

### Adding a group

| Field | Meaning |
|---|---|
| Name | e.g. *Power supply problem* |
| Bits | Multi-select over the bits you have already defined, shown by name. |
| Logic | *Any* (OR, the default) or *All* (AND). |
| Entity type | As above. |
| Invert | Flips the result of the whole group. |

Members are evaluated **after their own inversion**, so a bit marked as inverted contributes its
meaning, not its raw value. You never write the same inversion twice.

## Templates

Ten identical inverters should not mean clicking through the same twenty bits ten times.
**Export as template** and **Import from template** are two entries in the Configure menu.

Configure one device by hand, export it, and apply the result to the rest. Templates are plain
YAML in `bitfield_templates` in your Home Assistant configuration directory, so they can be
hand-edited, shared and reviewed:

```yaml
name: Growatt SPH — inverter status word
version: 1

bits:
  - index: 0
    name: Overvoltage
    device_class: problem
  - index: 7
    name: Emergency stop
    device_class: safety
    invert: true

groups:
  - name: Power supply problem
    bits: [0, 1, 2, 3]
    logic: any
    device_class: problem
```

Groups reference bits by **index**, so a template stands on its own anywhere. Importing offers
either merging — existing bits are kept and only what is missing gets added, so applying the same
template twice changes nothing — or replacing everything.

**[The full template format, with every field and validation
rule →](custom_components/bitfield/examples/README.md)**

Your templates survive updates and an uninstall; delete the directory yourself if you no longer
need it.

Up to version 1.1.0 templates were kept in `custom_components/bitfield/templates/`. They are moved
to the new directory when Home Assistant starts. **If you update by hand, copy your templates out
of that directory first** in case you replace the whole integration directory.

## Devices

Since Home Assistant 2026.8 [a device belongs to exactly one config
entry](https://developers.home-assistant.io/blog/2026/07/21/device-registry-single-config-entry/),
so the generated entities cannot be placed on the source's own device card.

Bitfield therefore creates its own device, named after the source entity, and links it to the
source's device with `via_device`. The frontend renders that as a connection, so the bits show up
next to the device they belong to rather than floating loose.

## How values are read

The source state is parsed as an integer. `"1029"` is an integer; so is `"1029.0"`, because Home
Assistant states are strings and a whole number often picks up a trailing `.0` on the way through
a template or a scaling step. A genuinely fractional value is not, and neither is a hex string —
both make every entity unavailable rather than guessing.

### Signed sources

Python integers have no fixed width, so a negative source value behaves as an infinitely
sign-extended two's complement number. For a signed 16-bit register reporting `-1`, bit 15 reads
1, which is correct — but so does bit 20, which does not exist.

In practice this only matters if you name a bit above the sign bit. The integration logs an
informational message the first time it sees a negative value so the cause is findable.

## Troubleshooting

**A bit is always on.** Check the `raw_value` attribute of the entity in Developer tools → States
and confirm the index. If the source reports negative values, see *Signed sources* above.

**Everything is unavailable.** The source is unavailable, unknown, or not a whole number. Check
the source entity directly — this is deliberate, not a failure to parse.

**A group is unavailable.** All of its member bits were deleted. Edit the group and pick new ones.

**Enable debug logging:**

```yaml
logger:
  logs:
    custom_components.bitfield: debug
```

## Support

If you find this integration useful, you can support the development:

[![Buy Me a Coffee](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://buymeacoffee.com/metaathron)

## License

This project is licensed under the MIT License.

Copyright (c) 2026 [metaathron](https://github.com/metaathron/)

You are free to use, modify, and distribute this software in accordance with the MIT License.

If you find this project useful, attribution and a link back to the original repository are
appreciated: <https://github.com/metaathron/ha-bitfield>
