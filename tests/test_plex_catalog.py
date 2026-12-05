"""Regression tests for cross-library Plex copy discovery (no HA runtime)."""
import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "powerlink"
package = types.ModuleType("powerlink_catalog_stage")
package.__path__ = [str(ROOT)]
sys.modules.setdefault("powerlink_catalog_stage", package)

aiohttp = types.ModuleType("aiohttp")
aiohttp.ClientError = type("ClientError", (Exception,), {})
ha = types.ModuleType("homeassistant")
helpers = types.ModuleType("homeassistant.helpers")
client = types.ModuleType("homeassistant.helpers.aiohttp_client")
client.async_get_clientsession = lambda hass: None
with patch.dict(sys.modules, {
    "aiohttp": aiohttp, "homeassistant": ha,
    "homeassistant.helpers": helpers,
    "homeassistant.helpers.aiohttp_client": client,
}):
    catalog = importlib.import_module("powerlink_catalog_stage.plex_catalog")
    handoff = importlib.import_module("powerlink_catalog_stage.handoff")

GUID = "plex://episode/example"
SHOW = "plex://show/example"
ENTRY = {
    "kind": "episode", "title": "That's Example", "guid": GUID,
    "server_id": "server", "rating_key": "20002",
    "show_guid": SHOW, "show_title": "Test Show", "season": 7, "episode": 4,
}

def row(rating, resolution, **changes):
    return {
        "type": "episode", "title": ENTRY["title"], "ratingKey": rating,
        "guid": GUID, "grandparentGuid": SHOW, "parentIndex": 7, "index": 4,
        "Media": [{"videoResolution": resolution, "id": rating, "bitrate": 5000}],
        **changes,
    }

class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps({"MediaContainer": payload}).encode()
        self.content = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def raise_for_status(self):
        pass

    async def iter_chunked(self, size):
        # Deliberately split the JSON to test complete-body reads.
        yield self.payload[:17]
        yield self.payload[17:]

class FakeSession:
    def __init__(self):
        self.calls = []
        self.empty = False

    def get(self, url, *, params, headers, allow_redirects):
        path = url.removeprefix("http://plex")
        self.calls.append((path, params))
        if path == "/library/sections":
            return FakeResponse({"Directory": [
                {"key": "1", "type": "show", "title": "TV Shows"},
                {"key": "2", "type": "show", "title": "TV Shows [4K]"},
                {"key": "3", "type": "movie", "title": "Movies"},
            ]})
        if self.empty or params["title"].startswith("="):
            return FakeResponse({"Metadata": []})
        if path == "/library/sections/1/all":
            return FakeResponse({"Metadata": [
                row("10001", "1080"),
                row("wrong", "1080", guid="plex://episode/other",
                    grandparentGuid="plex://show/other"),
            ]})
        if path == "/library/sections/2/all":
            return FakeResponse({"Metadata": [row("20002", "4k")]})
        return FakeResponse({"Metadata": []})

class PlexCatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_plain_title_queries_both_sections_and_picks_correct_resolution(self):
        session = FakeSession()
        with patch.object(catalog, "async_get_clientsession", return_value=session):
            resolver = catalog.PlexCopyCatalog(None, "http://plex", "token")
            copies = await resolver.find_copies(ENTRY)
            self.assertEqual({c["rating_key"] for c in copies}, {"10001", "20002"})
            self.assertEqual({c["library_title"] for c in copies},
                             {"TV Shows", "TV Shows [4K]"})
            for resolution, expected in [(1080, "10001"), (2160, "20002")]:
                self.assertEqual(
                    handoff.choose_copy(ENTRY, copies, handoff.DevicePolicy(resolution))["rating_key"],
                    expected,
                )
            self.assertEqual([path for path, _ in session.calls], [
                "/library/sections", "/library/sections/1/all", "/library/sections/2/all"
            ])
            self.assertTrue(all(params["title"] == ENTRY["title"]
                                for _, params in session.calls[1:]))
            self.assertEqual(await resolver.find_copies(ENTRY), copies)
            self.assertEqual(len(session.calls), 3)

    async def test_active_shuffle_keeps_queue_cursor_and_position(self):
        session = FakeSession()
        with patch.object(catalog, "async_get_clientsession", return_value=session):
            resolver = catalog.PlexCopyCatalog(None, "http://plex", "token")
            entry = {**ENTRY, "copies": [{
                "server_id": "server", "rating_key": "20002", "height": 2160,
                "guid": GUID, "bitrate_kbps": 5000,
            }]}
            snap = handoff.QueueSnapshot.parse({
                "schema": 1, "items": [entry, entry], "current_index": 1,
                "position_ms": 123456, "shuffled": True,
                "context_key": "powershuffle:test", "source_device": "living",
                "profile_id": "profile",
            })
            planner = handoff.WindowPlanner(snap, handoff.DevicePolicy(1080),
                                           resolver.find_copies)
            current = await planner.ensure_current_playable()
            self.assertEqual(current["media"]["rating_key"], "10001")
            self.assertEqual(snap.header()["current_index"], 1)
            self.assertEqual(snap.header()["position_ms"], 123456)
            self.assertEqual(snap.header()["total"], 2)
            self.assertTrue(snap.header()["shuffled"])

    async def test_empty_lookup_is_retryable(self):
        session = FakeSession()
        session.empty = True
        with patch.object(catalog, "async_get_clientsession", return_value=session):
            resolver = catalog.PlexCopyCatalog(None, "http://plex", "token")
            self.assertEqual(await resolver.find_copies(ENTRY), [])
            session.empty = False
            self.assertEqual(len(await resolver.find_copies(ENTRY)), 2)

    async def test_server_mismatch_is_not_relabelled(self):
        session = FakeSession()
        with patch.object(catalog, "async_get_clientsession", return_value=session):
            resolver = catalog.PlexCopyCatalog(None, "http://plex", "token", server_id="other")
            self.assertEqual(await resolver.find_copies(ENTRY), [])
            self.assertEqual(session.calls, [])

if __name__ == "__main__":
    unittest.main()
