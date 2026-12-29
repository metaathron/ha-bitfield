"""Config and options flow for the Bitfield integration.

The config entry holds only the source entity. Bits and groups live in the
entry options — deliberately not as config subentries: every bit and group
shares one device, and a device cannot belong to several subentries at once.

Both flows edit through the same menu. Adding the integration therefore runs
straight on into defining bits instead of dropping the user on a bare entry,
and Configure reopens the very same steps later. Everything happens on a
working copy that is written once at Finish, so a session of edits — or a
twenty-bit template import — costs a single reload.

Every step rendered here has a matching ``async_step_`` method. A step id
without one raises inside the frontend and surfaces as a bare "Unknown error
occurred", which is worth remembering before inventing a new screen.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util import slugify
import voluptuous as vol

from .const import (
    CONF_BITS,
    CONF_CREATE_ENTITY,
    CONF_DEVICE_CLASS,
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
    CONFIG_VERSION,
    DEVICE_CLASS_OPTIONS,
    DOMAIN,
    LOGIC_ANY,
    LOGIC_OPTIONS,
    MAX_BIT_INDEX,
    MODE_MERGE,
    MODE_OPTIONS,
    PREFIX_BIT,
    PREFIX_GROUP,
    SOURCE_DOMAINS,
)
from .coordinator import default_title
from .template import (
    EXAMPLES_DIRECTORY,
    TEMPLATE_SUFFIXES,
    TEMPLATES_DIRNAME,
    TemplateError,
    apply_template,
    dump_template,
    list_template_files,
    move_legacy_templates,
    new_id,
    read_template_file,
    template_from_options,
    write_template_file,
)

_LOGGER = logging.getLogger(__name__)

TEMPLATE_FORMAT_URL = (
    "https://github.com/metaathron/ha-bitfield"
    "/blob/main/custom_components/bitfield/examples/README.md"
)
# Tells a shipped example from a file of the user with the same name.
EXAMPLE_PREFIX = "examples/"

MENU_OPTIONS = [
    "add_bit",
    "add_group",
    "edit",
    "remove",
    "import_template",
    "export_template",
    "finish",
]


# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------


def _source_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    """Schema for picking the source entity."""
    current = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_SOURCE,
                description={"suggested_value": current.get(CONF_SOURCE)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=SOURCE_DOMAINS)
            ),
            vol.Optional(
                CONF_NAME,
                description={"suggested_value": current.get(CONF_NAME)},
            ): selector.TextSelector(),
        }
    )


def _device_class_selector() -> selector.SelectSelector:
    """Selector listing the binary_sensor device classes."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=DEVICE_CLASS_OPTIONS,
            mode=selector.SelectSelectorMode.DROPDOWN,
            translation_key="device_class",
            sort=True,
        )
    )


def _bit_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    """Schema for a single bit."""
    current = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                CONF_NAME, description={"suggested_value": current.get(CONF_NAME)}
            ): selector.TextSelector(),
            vol.Required(
                CONF_INDEX, description={"suggested_value": current.get(CONF_INDEX)}
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=MAX_BIT_INDEX,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_DEVICE_CLASS,
                description={"suggested_value": current.get(CONF_DEVICE_CLASS)},
            ): _device_class_selector(),
            vol.Required(
                CONF_INVERT, default=current.get(CONF_INVERT, False)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_CREATE_ENTITY, default=current.get(CONF_CREATE_ENTITY, True)
            ): selector.BooleanSelector(),
        }
    )


def _group_schema(
    bits: list[dict[str, Any]], defaults: dict[str, Any] | None = None
) -> vol.Schema:
    """Schema for a group of bits."""
    current = defaults or {}

    ordered = sorted(bits, key=lambda bit: bit[CONF_INDEX])
    options = [
        selector.SelectOptionDict(
            value=bit[CONF_ID],
            label=f"{bit[CONF_NAME]} (bit {bit[CONF_INDEX]})",
        )
        for bit in ordered
    ]

    # A member whose bit was deleted in the meantime is not a valid option any
    # more; keeping it in the suggested value would break the selector.
    valid = {bit[CONF_ID] for bit in ordered}
    selected = [
        member for member in current.get(CONF_MEMBERS, []) or [] if member in valid
    ]

    return vol.Schema(
        {
            vol.Required(
                CONF_NAME, description={"suggested_value": current.get(CONF_NAME)}
            ): selector.TextSelector(),
            vol.Required(
                CONF_MEMBERS, description={"suggested_value": selected}
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_LOGIC, default=current.get(CONF_LOGIC, LOGIC_ANY)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=LOGIC_OPTIONS,
                    mode=selector.SelectSelectorMode.LIST,
                    translation_key="logic",
                )
            ),
            vol.Optional(
                CONF_DEVICE_CLASS,
                description={"suggested_value": current.get(CONF_DEVICE_CLASS)},
            ): _device_class_selector(),
            vol.Required(
                CONF_INVERT, default=current.get(CONF_INVERT, False)
            ): selector.BooleanSelector(),
        }
    )


def _source_in_use(
    hass: HomeAssistant, source: str, ignore_entry_id: str | None = None
) -> bool:
    """Return True when another Bitfield entry already decodes this entity."""
    return any(
        entry.data.get(CONF_SOURCE) == source and entry.entry_id != ignore_entry_id
        for entry in hass.config_entries.async_entries(DOMAIN)
    )


def _template_filename(requested: str, fallback: str) -> str:
    """Turn user input into a safe file name inside the templates directory."""
    name = (requested or "").strip() or fallback
    # Only the final component, so a path cannot escape the directory.
    name = name.replace("\\", "/").rsplit("/", 1)[-1]

    stem, _, suffix = name.rpartition(".")
    if suffix and f".{suffix.lower()}" in TEMPLATE_SUFFIXES:
        name = stem

    return f"{slugify(name) or 'template'}.yaml"


# --------------------------------------------------------------------------
# The editor, shared by both flows
# --------------------------------------------------------------------------


class _BitfieldEditor:
    """Menu and forms for defining bits and groups.

    Mixed into both the config flow and the options flow so that adding the
    integration and reconfiguring it later are literally the same screens.
    Subclasses supply where the working copy comes from and where it goes.
    """

    # Set per instance by _ensure_loaded; class-level None keeps the mixin
    # free of an __init__ that would have to cooperate with two base classes.
    _bits: list[dict[str, Any]] | None = None
    _groups: list[dict[str, Any]] | None = None
    _target: str | None = None
    _notice: dict[str, str] | None = None

    # -- to be provided by the concrete flow -------------------------------

    @callback
    def _initial_config(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return the bits and groups to start editing from."""
        return [], []

    @callback
    def _editor_title(self) -> str:
        """Return a name for this bitfield, used when exporting."""
        raise NotImplementedError

    async def _async_save(self) -> ConfigFlowResult:
        """Persist the working copy."""
        raise NotImplementedError

    # -- helpers ----------------------------------------------------------

    @callback
    def _ensure_loaded(self) -> None:
        """Take a working copy, once."""
        if self._bits is None:
            self._bits, self._groups = self._initial_config()
            self._notice = {}

    @callback
    def _pick_options(self) -> list[selector.SelectOptionDict]:
        """Every bit and group as one selectable list."""
        options = [
            selector.SelectOptionDict(
                value=f"{PREFIX_BIT}{bit[CONF_ID]}",
                label=f"Bit {bit[CONF_INDEX]} — {bit[CONF_NAME]}",
            )
            for bit in sorted(self._bits, key=lambda item: item[CONF_INDEX])
        ]
        options.extend(
            selector.SelectOptionDict(
                value=f"{PREFIX_GROUP}{group[CONF_ID]}",
                label=f"{group[CONF_NAME]} ({len(group.get(CONF_MEMBERS, []))})",
            )
            for group in self._groups
        )
        return options

    @callback
    def _find(
        self, collection: list[dict[str, Any]], item_id: str
    ) -> dict[str, Any] | None:
        """Return the entry with this id, or None."""
        return next((item for item in collection if item[CONF_ID] == item_id), None)

    @callback
    def _index_in_use(self, index: int, ignore_id: str | None = None) -> bool:
        """Return True when another bit already uses the index."""
        return any(
            bit[CONF_INDEX] == index and bit[CONF_ID] != ignore_id for bit in self._bits
        )

    async def _async_notice(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Show a message with nothing but a confirm button, then go back."""
        if user_input is not None:
            return await self.async_step_menu()
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({}),
            description_placeholders=self._notice or {},
        )

    # -- menu -------------------------------------------------------------

    async def async_step_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the main menu."""
        self._ensure_loaded()
        return self.async_show_menu(
            step_id="menu",
            menu_options=MENU_OPTIONS,
            description_placeholders={
                "bits": str(len(self._bits)),
                "groups": str(len(self._groups)),
            },
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Write the working copy out."""
        self._ensure_loaded()
        return await self._async_save()

    # -- bits -------------------------------------------------------------

    async def async_step_add_bit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a bit."""
        self._ensure_loaded()
        return await self._async_bit_form(user_input, None, "add_bit")

    async def async_step_edit_bit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the bit chosen in the Edit step."""
        existing = self._find(self._bits, self._target or "")
        if existing is None:
            return await self.async_step_menu()
        return await self._async_bit_form(user_input, existing, "edit_bit")

    async def _async_bit_form(
        self,
        user_input: dict[str, Any] | None,
        existing: dict[str, Any] | None,
        step_id: str,
    ) -> ConfigFlowResult:
        """Shared implementation of adding and editing a bit."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            index = int(user_input[CONF_INDEX])

            if not name:
                errors[CONF_NAME] = "name_required"
            elif self._index_in_use(
                index, ignore_id=existing[CONF_ID] if existing else None
            ):
                errors[CONF_INDEX] = "index_in_use"

            if not errors:
                record = {
                    CONF_ID: existing[CONF_ID] if existing else new_id(),
                    CONF_NAME: name,
                    CONF_INDEX: index,
                    CONF_DEVICE_CLASS: user_input.get(CONF_DEVICE_CLASS) or None,
                    CONF_INVERT: user_input.get(CONF_INVERT, False),
                    CONF_CREATE_ENTITY: user_input.get(CONF_CREATE_ENTITY, True),
                }
                if existing is None:
                    self._bits.append(record)
                else:
                    self._bits[self._bits.index(existing)] = record
                return await self.async_step_menu()

        return self.async_show_form(
            step_id=step_id,
            data_schema=_bit_schema(user_input or existing),
            errors=errors,
        )

    # -- groups -----------------------------------------------------------

    async def async_step_add_group(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a group."""
        self._ensure_loaded()
        if not self._bits:
            self._notice = {}
            return await self.async_step_no_bits()
        return await self._async_group_form(user_input, None, "add_group")

    async def async_step_no_bits(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tell the user a group needs bits to combine."""
        return await self._async_notice("no_bits", user_input)

    async def async_step_edit_group(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the group chosen in the Edit step."""
        existing = self._find(self._groups, self._target or "")
        if existing is None:
            return await self.async_step_menu()
        return await self._async_group_form(user_input, existing, "edit_group")

    async def _async_group_form(
        self,
        user_input: dict[str, Any] | None,
        existing: dict[str, Any] | None,
        step_id: str,
    ) -> ConfigFlowResult:
        """Shared implementation of adding and editing a group."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = (user_input.get(CONF_NAME) or "").strip()
            members = list(user_input.get(CONF_MEMBERS) or [])

            if not name:
                errors[CONF_NAME] = "name_required"
            elif not members:
                errors[CONF_MEMBERS] = "members_required"

            if not errors:
                record = {
                    CONF_ID: existing[CONF_ID] if existing else new_id(),
                    CONF_NAME: name,
                    CONF_MEMBERS: members,
                    CONF_LOGIC: user_input.get(CONF_LOGIC, LOGIC_ANY),
                    CONF_DEVICE_CLASS: user_input.get(CONF_DEVICE_CLASS) or None,
                    CONF_INVERT: user_input.get(CONF_INVERT, False),
                }
                if existing is None:
                    self._groups.append(record)
                else:
                    self._groups[self._groups.index(existing)] = record
                return await self.async_step_menu()

        return self.async_show_form(
            step_id=step_id,
            data_schema=_group_schema(self._bits, user_input or existing),
            errors=errors,
        )

    # -- edit picker ------------------------------------------------------

    async def async_step_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to edit, then route to the right form."""
        self._ensure_loaded()
        options = self._pick_options()
        if not options:
            return await self.async_step_menu()

        if user_input is not None:
            target = user_input[CONF_TARGET]
            if target.startswith(PREFIX_BIT):
                self._target = target.removeprefix(PREFIX_BIT)
                return await self.async_step_edit_bit()
            self._target = target.removeprefix(PREFIX_GROUP)
            return await self.async_step_edit_group()

        return self.async_show_form(
            step_id="edit",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TARGET): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options, mode=selector.SelectSelectorMode.LIST
                        )
                    )
                }
            ),
        )

    # -- remove -----------------------------------------------------------

    async def async_step_remove(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Delete bits and groups, and their entities."""
        self._ensure_loaded()
        options = self._pick_options()
        if not options:
            return await self.async_step_menu()

        if user_input is not None:
            targets = set(user_input.get(CONF_TARGET) or [])
            bit_ids = {
                target.removeprefix(PREFIX_BIT)
                for target in targets
                if target.startswith(PREFIX_BIT)
            }
            group_ids = {
                target.removeprefix(PREFIX_GROUP)
                for target in targets
                if target.startswith(PREFIX_GROUP)
            }

            self._bits = [bit for bit in self._bits if bit[CONF_ID] not in bit_ids]
            self._groups = [
                group for group in self._groups if group[CONF_ID] not in group_ids
            ]
            # A removed bit must not linger in any group's member list.
            for group in self._groups:
                group[CONF_MEMBERS] = [
                    member
                    for member in group.get(CONF_MEMBERS, [])
                    if member not in bit_ids
                ]
            return await self.async_step_menu()

        return self.async_show_form(
            step_id="remove",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TARGET): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    # -- templates --------------------------------------------------------

    def _templates_directory(self) -> Path:
        """Return the directory of the user's templates."""
        return Path(self.hass.config.path(TEMPLATES_DIRNAME))

    async def async_step_import_template(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create bits and groups in bulk from a template file."""
        self._ensure_loaded()
        directory = self._templates_directory()

        def _list_files() -> dict[str, Path]:
            # Not done by async_setup before the first bitfield is added.
            move_legacy_templates(directory)
            own = {path.name: path for path in list_template_files(directory)}
            shipped = list_template_files(EXAMPLES_DIRECTORY)
            return own | {f"{EXAMPLE_PREFIX}{path.name}": path for path in shipped}

        try:
            files = await self.hass.async_add_executor_job(_list_files)
        except OSError as err:
            _LOGGER.error("Cannot list templates in %s: %s", directory, err)
            self._notice = {"path": str(directory), "error": str(err)}
            return await self.async_step_templates_unreadable()

        if not files:
            self._notice = {"path": str(directory)}
            return await self.async_step_no_templates()

        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {
            "path": str(directory),
            "format_url": TEMPLATE_FORMAT_URL,
            "error": "",
        }

        if user_input is not None:
            selected = user_input[CONF_TEMPLATE]
            # Deleted since the form was shown: reported as not found below.
            path = files.get(selected, directory / Path(selected).name)
            try:
                template = await self.hass.async_add_executor_job(
                    read_template_file, path
                )
            except TemplateError as err:
                errors["base"] = err.code
                placeholders["error"] = err.message
            except Exception as err:  # noqa: BLE001 - never lose the reason
                _LOGGER.exception("Unexpected failure reading template %s", path)
                errors["base"] = "unexpected_error"
                placeholders["error"] = f"{type(err).__name__}: {err}"
            else:
                self._bits, self._groups, created, skipped = apply_template(
                    self._bits, self._groups, template, user_input[CONF_MODE]
                )
                self._notice = {
                    "template": template.name,
                    "created": str(created),
                    "skipped": str(skipped),
                }
                return await self.async_step_imported()

        return self.async_show_form(
            step_id="import_template",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TEMPLATE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    value=key, label=key.rpartition(".")[0]
                                )
                                for key in files
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_MODE, default=MODE_MERGE
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=MODE_OPTIONS,
                            mode=selector.SelectSelectorMode.LIST,
                            translation_key="mode",
                        )
                    ),
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_imported(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Report what the import did."""
        return await self._async_notice("imported", user_input)

    async def async_step_no_templates(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Report that the templates directory is empty."""
        return await self._async_notice("no_templates", user_input)

    async def async_step_templates_unreadable(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Report that the templates directory could not be listed."""
        return await self._async_notice("templates_unreadable", user_input)

    async def async_step_export_template(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Write the working copy out as a reusable template file."""
        self._ensure_loaded()
        if not self._bits:
            self._notice = {}
            return await self.async_step_nothing_to_export()

        directory = self._templates_directory()
        title = self._editor_title()
        template = template_from_options(title, self._bits, self._groups)

        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {
            "bits": str(len(template.bits)),
            "groups": str(len(template.groups)),
            "path": str(directory),
            "error": "",
        }

        if user_input is not None:
            path = directory / _template_filename(user_input[CONF_FILENAME], title)
            try:
                content = dump_template(template)
                await self.hass.async_add_executor_job(
                    write_template_file, path, content
                )
            except TemplateError as err:
                errors["base"] = err.code
                placeholders["error"] = err.message
            except Exception as err:  # noqa: BLE001 - never lose the reason
                _LOGGER.exception("Unexpected failure writing template %s", path)
                errors["base"] = "unexpected_error"
                placeholders["error"] = f"{type(err).__name__}: {err}"
            else:
                self._notice = {"path": str(path)}
                return await self.async_step_exported()

        return self.async_show_form(
            step_id="export_template",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_FILENAME,
                        description={"suggested_value": _template_filename("", title)},
                    ): selector.TextSelector()
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_exported(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Report where the template was written."""
        return await self._async_notice("exported", user_input)

    async def async_step_nothing_to_export(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Report that there is nothing worth exporting yet."""
        return await self._async_notice("nothing_to_export", user_input)


# --------------------------------------------------------------------------
# Config flow
# --------------------------------------------------------------------------


class BitfieldConfigFlow(_BitfieldEditor, ConfigFlow, domain=DOMAIN):
    """Set up a bitfield: pick the source, then define its bits right away."""

    VERSION = CONFIG_VERSION

    _source: str | None = None
    _title: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> BitfieldOptionsFlow:
        """Return the options flow, which reopens the same editor."""
        return BitfieldOptionsFlow()

    @callback
    def _editor_title(self) -> str:
        """The name chosen in the first step."""
        return self._title or ""

    async def _async_save(self) -> ConfigFlowResult:
        """Create the entry with everything defined in one go."""
        return self.async_create_entry(
            title=self._title or "",
            data={CONF_SOURCE: self._source},
            options={CONF_BITS: self._bits, CONF_GROUPS: self._groups},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the source entity, then continue straight into the editor."""
        errors: dict[str, str] = {}

        if user_input is not None:
            source = user_input[CONF_SOURCE]
            if _source_in_use(self.hass, source):
                errors[CONF_SOURCE] = "source_in_use"
            else:
                name = (user_input.get(CONF_NAME) or "").strip()
                self._source = source
                self._title = name or default_title(self.hass, source)
                return await self.async_step_menu()

        return self.async_show_form(
            step_id="user", data_schema=_source_schema(user_input), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the source entity or the name. Bits are edited elsewhere."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            source = user_input[CONF_SOURCE]
            if _source_in_use(self.hass, source, ignore_entry_id=entry.entry_id):
                errors[CONF_SOURCE] = "source_in_use"
            else:
                name = (user_input.get(CONF_NAME) or "").strip()
                return self.async_update_reload_and_abort(
                    entry,
                    title=name or default_title(self.hass, source),
                    data={**entry.data, CONF_SOURCE: source},
                )

        defaults = user_input or {
            CONF_SOURCE: entry.data.get(CONF_SOURCE),
            CONF_NAME: entry.title,
        }
        return self.async_show_form(
            step_id="reconfigure", data_schema=_source_schema(defaults), errors=errors
        )


# --------------------------------------------------------------------------
# Options flow
# --------------------------------------------------------------------------


class BitfieldOptionsFlow(_BitfieldEditor, OptionsFlow):
    """Reopen the editor on an existing entry."""

    @callback
    def _initial_config(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Start from what is stored."""
        options = self.config_entry.options
        return (
            [dict(bit) for bit in options.get(CONF_BITS, [])],
            [dict(group) for group in options.get(CONF_GROUPS, [])],
        )

    @callback
    def _editor_title(self) -> str:
        """The entry's own name."""
        return self.config_entry.title

    async def _async_save(self) -> ConfigFlowResult:
        """Write the working copy to the entry options."""
        return self.async_create_entry(
            title="", data={CONF_BITS: self._bits, CONF_GROUPS: self._groups}
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Entry point required by Home Assistant; the menu does the work."""
        return await self.async_step_menu()
