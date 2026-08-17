"""Authenticated HTTP API for reading/writing the Everrise Dashboard's
config.json, replacing the old unauthenticated static-file approach.

Deep validation of the dashboard's config shape (rooms, cameras, header
stats, etc.) deliberately does NOT live here — that schema is defined and
kept up to date on the frontend (a zod schema mirroring the TypeScript
types in the dashboard repo), and the frontend validates before ever PUTing
here. This view only does structural sanity checks plus a safe write.
"""

from __future__ import annotations

import json
import logging
import os
from http import HTTPStatus
from pathlib import Path
from uuid import uuid4

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import CONF_FILENAME, CONF_FOLDER, DEFAULT_FILENAME, DEFAULT_FOLDER, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _base_dir(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DOMAIN))


def _resolve_config_path(hass: HomeAssistant, folder: str, filename: str) -> Path | None:
    """Resolve the on-disk config path, rejecting anything that would
    escape the integration's own base directory (defense in depth — the
    folder/filename were already pattern-validated at config_flow time,
    but a request-time re-check costs nothing)."""
    base = _base_dir(hass).resolve()
    candidate = (base / folder / filename).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    return candidate


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{uuid4().hex}")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)  # atomic on POSIX and Windows; tmp is on the same filesystem


class DashboardConfigView(HomeAssistantView):
    """GET/PUT the dashboard's config.json.

    GET is available to any logged-in user (the dashboard itself needs it
    to boot). PUT/POST additionally require an admin user, since this
    endpoint can rewrite every entity reference used across the house.
    """

    url = "/api/everrise_dashboard/config"
    name = "api:everrise_dashboard:config"
    # requires_auth defaults to True on the base class — left unset deliberately.

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    def _entry_options(self) -> tuple[str, str] | None:
        entries = self._hass.config_entries.async_entries(DOMAIN)
        if not entries:
            return None
        entry = entries[0]
        folder = entry.options.get(CONF_FOLDER, DEFAULT_FOLDER)
        filename = entry.options.get(CONF_FILENAME, DEFAULT_FILENAME)
        return folder, filename

    async def get(self, request: web.Request) -> web.Response:
        options = self._entry_options()
        if options is None:
            return self.json_message(
                "Everrise Dashboard Config Bridge is installed but not configured.",
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
        folder, filename = options
        path = _resolve_config_path(self._hass, folder, filename)
        if path is None:
            return self.json_message("Invalid folder/filename configuration.", HTTPStatus.BAD_REQUEST)
        if not path.exists():
            return self.json_message(f"No config saved yet at {path}.", HTTPStatus.NOT_FOUND)

        try:
            data = await self._hass.async_add_executor_job(_read_json, path)
        except (OSError, json.JSONDecodeError) as err:
            _LOGGER.error("Failed reading %s: %s", path, err)
            return self.json_message("Could not read the saved config file.", HTTPStatus.INTERNAL_SERVER_ERROR)

        return self.json(data)

    async def _write(self, request: web.Request) -> web.Response:
        hass_user = request.get("hass_user")
        if hass_user is None or not hass_user.is_admin:
            return self.json_message(
                "Only an admin user can edit the dashboard config.", HTTPStatus.FORBIDDEN
            )

        options = self._entry_options()
        if options is None:
            return self.json_message(
                "Everrise Dashboard Config Bridge is installed but not configured.",
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
        folder, filename = options
        path = _resolve_config_path(self._hass, folder, filename)
        if path is None:
            return self.json_message("Invalid folder/filename configuration.", HTTPStatus.BAD_REQUEST)

        try:
            payload = await request.json()
        except (json.JSONDecodeError, ValueError):
            return self.json_message("Request body was not valid JSON.", HTTPStatus.BAD_REQUEST)

        if not isinstance(payload, dict) or "household" not in payload or "headerStats" not in payload:
            return self.json_message(
                'Config must be a JSON object with at least "household" and "headerStats" keys.',
                HTTPStatus.BAD_REQUEST,
            )

        try:
            await self._hass.async_add_executor_job(_write_json_atomic, path, payload)
        except OSError as err:
            _LOGGER.error("Failed writing %s: %s", path, err)
            return self.json_message("Could not save the config file.", HTTPStatus.INTERNAL_SERVER_ERROR)

        return self.json(payload)

    async def put(self, request: web.Request) -> web.Response:
        return await self._write(request)

    async def post(self, request: web.Request) -> web.Response:
        return await self._write(request)
