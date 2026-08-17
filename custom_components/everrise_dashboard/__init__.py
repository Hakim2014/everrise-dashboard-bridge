"""The Everrise Dashboard Config Bridge integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .http import DashboardConfigView

PLATFORMS: list[str] = []


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})

    # The HTTP view is registered once for the lifetime of this HA process —
    # aiohttp's router has no public "unregister route" API, so re-adding or
    # reloading the config entry must not try to register it twice. The view
    # itself looks up the live config entry (folder/filename options) fresh
    # on every request, so it stays correct across entry reloads/edits even
    # though the route registration itself is a one-time thing.
    if not hass.data[DOMAIN].get("view_registered"):
        hass.http.register_view(DashboardConfigView(hass))
        hass.data[DOMAIN]["view_registered"] = True

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # Nothing to tear down beyond what async_on_unload already handles —
    # the HTTP view stays registered (see note above) but will report 503
    # via DashboardConfigView._entry_options() once no entry remains.
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    # Options (folder/filename) are read fresh per-request by the view, so
    # no explicit reload action is needed here — this listener exists so
    # HA doesn't warn about an options flow with no update handling.
    return None
