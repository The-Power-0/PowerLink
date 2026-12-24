"""One shared manager for sidebar and Lovelace, with durable visibility."""
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.helpers.storage import Store

from .calibration_http import (
    CalibrationView, CalibrationJobView, CalibrationPublishView, CalibrationAppView, CalibrationSidebarView,
)

ASSET = "/powerlink-static/calibration.js"
MODULE_URL = ASSET + "?v=1.2.2"


class SidebarPreference:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass, 1, "powerlink.calibration_sidebar")
        self.hidden = False

    async def load(self):
        saved = await self.store.async_load()
        self.hidden = bool(saved and saved.get("hidden") is True)

    def register(self, *, update=False):
        frontend.async_register_built_in_panel(
            self.hass, component_name="custom",
            frontend_url_path="powerlink-calibration",
            sidebar_title=None if self.hidden else "PowerLink Calibration",
            sidebar_icon=None if self.hidden else "mdi:sync",
            config={"_panel_custom": {
                "name": "powerlink-calibration-panel", "module_url": MODULE_URL,
                "embed_iframe": False, "trust_external": False,
            }},
            require_admin=True, update=update,
        )

    async def set_hidden(self, hidden):
        if self.hidden != hidden:
            await self.store.async_save({"hidden": hidden})
            self.hidden = hidden
            self.register(update=True)


async def async_register_calibration(hass):
    sidebar = SidebarPreference(hass)
    await sidebar.load()
    await hass.http.async_register_static_paths([
        StaticPathConfig(ASSET, str(Path(__file__).with_name("calibration_panel.js")), False)
    ])
    frontend.add_extra_js_url(hass, MODULE_URL)
    hass.http.register_view(CalibrationView(sidebar))
    hass.http.register_view(CalibrationJobView())
    hass.http.register_view(CalibrationPublishView())
    hass.http.register_view(CalibrationAppView())
    hass.http.register_view(CalibrationSidebarView(sidebar))
    sidebar.register()

