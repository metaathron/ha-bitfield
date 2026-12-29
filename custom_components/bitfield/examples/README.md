# Bitfield templates

A template describes one register: which bits it has, what they mean, and which
groups combine them. Drop a `.yaml` file in `bitfield_templates` in your Home
Assistant configuration directory and it shows up under
**Import from template** on the integration page.

The quickest way to write one is not to write one: configure a device by hand,
then use **Export as template**. The file lands in the same directory.

> **Do not put your own templates next to this file.** This directory belongs to
> the integration and every update replaces it.

## Format

```yaml
name: Growatt SPH — inverter status word
version: 1

bits:
  - index: 0
    name: Overvoltage
    device_class: problem

  - index: 4
    name: Fan running
    device_class: running

  - index: 7
    name: Emergency stop
    device_class: safety
    invert: true      # active low: 0 means the condition is true
    entity: false     # no entity of its own, only a building block for groups

groups:
  - name: Power supply problem
    bits: [0, 1, 2, 3]
    logic: any        # any (default) or all
    device_class: problem
```

### Rules

| Key | Where | Required | Notes |
|---|---|---|---|
| `name` | top level | no | Falls back to the file name |
| `version` | top level | no | Must be `1` |
| `bits` | top level | **yes** | At least one |
| `index` | bit | **yes** | 0–63, counted from the least significant bit, unique |
| `name` | bit, group | **yes** | Whatever the bit means to you |
| `device_class` | bit, group | no | Any `binary_sensor` device class |
| `invert` | bit, group | no | Defaults to `false` |
| `entity` | bit | no | Defaults to `true` |
| `bits` | group | **yes** | Bit **indices**, all of which the template must define |
| `logic` | group | no | `any` or `all`, defaults to `any` |

Groups reference bits by index, never by name or id — a template has to make
sense on its own, on any installation.

An index the template does not define is rejected rather than silently ignored,
because a half-wired group is worse than a failed import.

## Contributing

Templates for real devices are welcome as pull requests, provided the register
map comes from the manufacturer's documentation and you say which document and
firmware version it was taken from. A wrong template is worse than no template:
it looks authoritative and silently mislabels faults. Names in contributed
templates should be in English; in your own, name things however you like.
