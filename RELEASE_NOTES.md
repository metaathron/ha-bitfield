## v1.2.0

### Fixed

- **Your templates are no longer deleted by an update.** They were kept in the directory of the integration, which every update replaces. They are now in `bitfield_templates` in the Home Assistant configuration directory.

Templates you already have are moved there when Home Assistant starts, if you update from the Marketplace or HACS. If you update by hand, copy them out of `custom_components/bitfield/templates/` first.

### Changed

- The example that comes with the integration is listed as `examples/example` when importing a template.
- Templates stay in place when the integration is uninstalled.

## v1.1.0

### New

- Diagnostics can be downloaded from the page of the integration. Names and the source entity are hidden.

### Changed

- Added the category shown in the Home Assistant Marketplace.
- **Requires Home Assistant 2026.8 or newer.** The device is now linked to the source device in the way Home Assistant requires from 2027.8 on.

### Development

- The installation steps in the README are hidden in the Home Assistant Marketplace.
- Tightened the permissions of the GitHub workflows, pinned the actions they use and added a security policy.
- Added tests, linting and Dependabot.

## v1.0.1

Release set to zipfile

## v1.0.0

First public release.

### Added

- Split an integer sensor into individually named `binary_sensor` entities, one per bit.
  Only bits you define exist; nothing is generated for the rest of the register.
- Per bit: a name, the index, an optional `binary_sensor` device class, inversion for
  active-low bits, and a switch to define a bit without giving it an entity of its own.
- Groups combining several bits into one entity, with *any* (OR) or *all* (AND) logic.
  A bit can belong to any number of groups and still have its own entity. Members are
  evaluated after their own inversion, so an inverted bit contributes its meaning rather
  than its raw value.
- YAML templates in `custom_components/bitfield/templates/`. Export a configured register
  and apply it to the next identical device. Groups reference bits by index, so a template
  stands on its own anywhere. Importing merges by default and is idempotent; replacing is
  opt-in.
- Setup runs straight on into the editor, so a device can be described in one sitting —
  pick the source, import a template or add bits by hand, Finish.
- Bits and groups are edited from a menu under Configure. The working copy is written once
  at Finish, so a session of edits, or a twenty-bit import, costs a single reload.
- Own icon and logo, displayed by Home Assistant 2026.3 and newer.
- Czech and English translations.

### Notes on behaviour

- *Unavailable* is kept distinct from *off*. If the source is unavailable, unknown, or not a
  whole number, every generated entity goes unavailable — a fault register that silently
  reads "no faults" because the device dropped off the bus is worse than no sensor at all.
- Bits are identified internally rather than by their index, so fixing a typo in an index or
  renaming a bit keeps the entity and its history.
- One state listener per source, regardless of how many bits and groups are configured.
- A negative source value is logged once as informational: the register is signed, and bits
  at or above the sign bit will always read 1.
