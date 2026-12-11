"""The Glovo integration."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .const import PLATFORMS
from .coordinator import GlovoConfigEntry, GlovoDataUpdateCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: GlovoConfigEntry) -> bool:
    """Set up Glovo from a config entry."""
    coordinator = GlovoDataUpdateCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    options = dict(entry.options)

    async def async_options_updated(
        hass: HomeAssistant, entry: GlovoConfigEntry
    ) -> None:
        # Saving rotated credentials must not reload the running coordinator.
        if entry.options != options:
            await hass.config_entries.async_reload(entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GlovoConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
