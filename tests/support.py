"""Small, explicit HA interface stubs for offline glue tests, not a HA runtime."""

from contextlib import contextmanager
from datetime import datetime
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "glovo"


def load_client():
    spec = importlib.util.spec_from_file_location(
        "glovo_client_test", COMPONENT / "glovo.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Marker:
    def __init__(self, key, default=None):
        self.key = key
        self.default = default


class Flow:
    def __init_subclass__(cls, **kwargs):
        pass

    def _async_current_entries(self):
        return []

    async def async_set_unique_id(self, value):
        self.unique_id = value

    def _abort_if_unique_id_configured(self):
        pass

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_update_reload_and_abort(self, entry, *, data):
        entry.data = data
        return {"type": "abort", "reason": "reauth_successful"}


class Generic:
    def __class_getitem__(cls, item):
        return cls


class Coordinator(Generic):
    def __init__(self, hass, logger, *, name, config_entry, update_interval):
        self.hass = hass
        self.config_entry = config_entry
        self.update_interval = update_interval


class AuthFailed(Exception):
    pass


class UpdateFailed(Exception):
    pass


class Entry:
    def __init__(self, token_json):
        self.data = {"token": token_json}
        self.options = {"scan_interval": 15}
        self.entry_id = "synthetic-entry"
        self.async_on_unload = Mock()
        self.add_update_listener = Mock(return_value=lambda: None)


class Hass:
    def __init__(self):
        self.updates = []
        self.config = SimpleNamespace(
            time_zone="Europe/Sofia",
            path=lambda value: "/nonexistent/glovo-test-fixtures",
        )
        self.config_entries = SimpleNamespace(
            async_update_entry=self.update_entry,
            async_reload=AsyncMock(),
            async_forward_entry_setups=AsyncMock(),
        )

    def update_entry(self, entry, *, data):
        self.updates.append(data)
        entry.data = data

    async def async_add_executor_job(self, func, *args):
        return func(*args)


@contextmanager
def integration_modules():
    """Import the real integration against only the HA interfaces it uses here."""
    modules = {}

    def module(name, **attrs):
        value = ModuleType(name)
        value.__dict__.update(attrs)
        modules[name] = value
        return value

    module("voluptuous", Required=Marker, Optional=Marker, Schema=lambda value: value)
    module("homeassistant")
    module(
        "homeassistant.config_entries",
        ConfigFlow=Flow,
        OptionsFlow=Flow,
        ConfigFlowResult=dict,
        ConfigEntry=Generic,
    )
    module("homeassistant.core", callback=lambda func: func, HomeAssistant=Hass)
    module(
        "homeassistant.const",
        Platform=SimpleNamespace(
            SENSOR="sensor",
            BINARY_SENSOR="binary_sensor",
            DEVICE_TRACKER="device_tracker",
        ),
    )
    module("homeassistant.exceptions", ConfigEntryAuthFailed=AuthFailed)
    selector = SimpleNamespace(
        TextSelector=lambda value: value,
        TextSelectorConfig=lambda **kwargs: kwargs,
        TextSelectorType=SimpleNamespace(PASSWORD="password"),
        NumberSelector=lambda value: value,
        NumberSelectorConfig=lambda **kwargs: kwargs,
        NumberSelectorMode=SimpleNamespace(BOX="box"),
    )
    module("homeassistant.helpers", selector=selector)
    module(
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=Coordinator,
        UpdateFailed=UpdateFailed,
    )
    module(
        "homeassistant.util",
        dt=SimpleNamespace(now=lambda zone: datetime.now(zone), get_time_zone=ZoneInfo),
    )
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location(
            "glovo_integration_test",
            COMPONENT / "__init__.py",
            submodule_search_locations=[str(COMPONENT)],
        )
        integration = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = integration
        spec.loader.exec_module(integration)
        from importlib import import_module

        flow = import_module("glovo_integration_test.config_flow")
        coordinator = import_module("glovo_integration_test.coordinator")
        yield integration, flow, coordinator
