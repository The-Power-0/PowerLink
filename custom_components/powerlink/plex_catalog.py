"""Targeted Plex equivalent lookup on HA, with bounded concurrent requests and cache.

This is NOT a library scanner. Each query is only made for the currently
requested queue window and verified against stable Plex/media identities.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict
from typing import Any, Mapping

from aiohttp import ClientError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .handoff import HandoffError, from_plex_queue_response
from .queue_collect import collect_plex_play_queue
from .plex_queue_response import decode_plex_queue_page, fetch_adaptive_queue_page


def _height(value: Any) -> int | None:
    if isinstance(value, int) and 0 < value <= 8640:
        return value
    if not isinstance(value, str):
        return None
    text = value.lower()
    if text in ("4k", "uhd", "2160p"):
        return 2160
    if text in ("sd", "480p"):
        return 480
    text = text.rstrip("p")
    if text.isdecimal():
        number = int(text)
        if 100 <= number <= 8640:
            return number
    return None


def _identity_matches(entry: Mapping, row: Mapping) -> bool:
    """Never equate two titles solely on a matching name."""
    incoming = entry.get("guid", "")
    candidate = row.get("guid", "")
    if incoming and candidate and incoming == candidate:
        return True
    if entry.get("kind") == "episode":
        if entry.get("season") is None or entry.get("episode") is None:
            return False
        if row.get("parentIndex") != entry["season"] or row.get("index") != entry["episode"]:
            return False
        if entry.get("show_guid") and row.get("grandparentGuid"):
            return entry["show_guid"] == row["grandparentGuid"]
        # Matching episode title/season without authoritative show identity
        # is unsafe: many different TV series have an episode called "Pilot".
        return False
    # A movie may have a different Plex GUID between libraries, but an
    # explicit shared external GUID is still required for safe cross-copy
    # matching. Title/year alone is insufficient for exact queue handoff.
    known = {g.get("id") for g in row.get("Guid", []) if isinstance(g, dict)}
    return bool(incoming and incoming in known)


class PlexCopyCatalog:
    """Optional Plex server resolver, never a poller or long-lived socket."""

    def __init__(self, hass, base_url: str, token: str, *, server_id: str = "") -> None:
        self.hass = hass
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.server_id = server_id
        self._cache: OrderedDict[tuple, tuple[float, list[dict]]] = OrderedDict()
        self._semaphore = asyncio.Semaphore(3)
        self._sections: tuple[float, list[dict]] | None = None
        self._sections_lock = asyncio.Lock()

    async def snapshot_from_plex_queue(self, source: Mapping[str, Any]):
        """Retrieve the *complete* Plex queue even if PMS caps each window.

        The Fire Stick sends a tiny queue reference. HA does all pagination,
        bounds its own memory/HTTP time and verifies count/version/order before
        any launch or device wake sequence can begin.
        """
        ref = source.get("queue_source")
        if not isinstance(ref, Mapping) or ref.get("type") != "plex_play_queue":
            raise HandoffError("Expected queue_source.type=plex_play_queue")
        queue_id, selected = ref.get("play_queue_id"), ref.get("selected_item_id")
        if isinstance(queue_id, bool) or not isinstance(queue_id, int) or queue_id < 1:
            raise HandoffError("Invalid source play_queue_id")
        if isinstance(selected, bool) or not isinstance(selected, int) or selected < 1:
            raise HandoffError("Invalid source selected_item_id")
        if self.server_id and ref.get("server_id") != self.server_id:
            raise HandoffError("Source queue belongs to a different Plex server")

        session = async_get_clientsession(self.hass)

        async def fetch_page(center: int, window: int) -> dict[str, Any]:
            # Preserve the current Plex queue: own=0 prevents stealing it
            # from the playing client. Never send an HA account token to Plex.
            try:
                async with session.get(
                    f"{self.base_url}/playQueues/{queue_id}",
                    params={
                        "center": str(center), "window": str(window),
                        "includeBefore": "1", "includeAfter": "1", "own": "0",
                    },
                    headers={
                        "X-Plex-Token": self.token,
                        "X-Plex-Product": "PowerLink",
                        "X-Plex-Client-Identifier": "powerlink-homeassistant",
                        "Accept": "application/json",
                    },
                    allow_redirects=False,
                ) as response:
                    return await decode_plex_queue_page(response)
            except (ClientError, OSError, TimeoutError) as err:
                # Preserve a safe error category, never log URLs, Plex token,
                # HTTP response bodies, or customer metadata.
                raise HandoffError(
                    f"Could not connect to Plex to read its play queue "
                    f"({type(err).__name__}). Check server URL, DNS/TLS "
                    "and Home Assistant container network connectivity."
                ) from err

        try:
            async with asyncio.timeout(45):
                async def sized_page(center: int, window: int) -> dict[str, Any]:
                    # Never download a giant Plex queue response. Retry the
                    # same unchanged center with a smaller per-side window
                    # if Plex metadata exceeds the 1.5 MB page cap.
                    return await fetch_adaptive_queue_page(fetch_page, center, window)

                container = await collect_plex_play_queue(
                    sized_page, play_queue_id=queue_id, selected_item_id=selected
                )
        except HandoffError:
            raise
        except TimeoutError as err:
            raise HandoffError(
                "Plex play queue capture exceeded 45 seconds. "
                "The source is still playing; check Plex responsiveness "
                "and retry with a smaller queue."
            ) from err
        except Exception as err:
            # Unexpected error categories are safe to report without exposing
            # server URLs, response bodies, tokens, or media titles.
            raise HandoffError(
                "Unexpected error retrieving the Plex play queue on Home Assistant "
                f"({type(err).__name__}). Check Home Assistant's PowerLink logs."
            ) from err
        return from_plex_queue_response(source, container)

    async def find_copies(self, entry: Mapping[str, Any]) -> list[dict[str, Any]]:
        key = (entry.get("server_id"), entry.get("kind"), entry.get("title"), entry.get("guid"),
               entry.get("show_guid"), entry.get("season"), entry.get("episode"))
        saved = self._cache.get(key)
        if saved is not None and time.monotonic() - saved[0] < 600:
            self._cache.move_to_end(key)
            return list(saved[1])
        async with self._semaphore:
            # Double-check after waiting on another queue-window request.
            saved = self._cache.get(key)
            if saved is not None and time.monotonic() - saved[0] < 600:
                return list(saved[1])
            copies = await self._lookup(entry)
            # A temporary Plex failure or newly added copy must be retryable.
            if copies:
                self._cache[key] = (time.monotonic(), copies)
                self._cache.move_to_end(key)
                while len(self._cache) > 256:
                    self._cache.popitem(last=False)
            return list(copies)

    async def _catalog_request(self, path: str, params: Mapping | None = None) -> dict:
        """Bound each optional request and never expose credentials in errors."""
        session = async_get_clientsession(self.hass)
        try:
            async with asyncio.timeout(5):
                async with session.get(
                    f"{self.base_url}{path}", params=params,
                    headers={"X-Plex-Token": self.token, "Accept": "application/json"},
                    allow_redirects=False,
                ) as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        body.extend(chunk)
                        if len(body) > 1_500_000:
                            return {}
                    data = json.loads(body)
        except (ClientError, OSError, TimeoutError, ValueError):
            return {}
        container = data.get("MediaContainer", {}) if isinstance(data, dict) else {}
        return container if isinstance(container, dict) else {}

    async def _library_sections(self) -> list[dict]:
        """Discover section IDs on demand, once per cache lifetime."""
        async with self._sections_lock:
            if self._sections and time.monotonic() - self._sections[0] < 600:
                return self._sections[1]
            data = await self._catalog_request("/library/sections")
            rows = data.get("Directory")
            if not isinstance(rows, list):
                return []
            sections = [
                row for row in rows
                if isinstance(row, dict)
                and row.get("type") in ("movie", "show")
                and str(row.get("key", "")).isascii()
                and str(row.get("key", "")).isdecimal()
            ][:32]
            self._sections = (time.monotonic(), sections)
            return sections

    async def _lookup(self, entry: Mapping[str, Any]) -> list[dict[str, Any]]:
        if (self.server_id and entry.get("server_id")
                and entry["server_id"] != self.server_id):
            return []
        kind = entry.get("kind")
        type_id = 1 if kind == "movie" else 4
        section_type = "movie" if kind == "movie" else "show"
        # Plex servers can return zero for title==value, particularly for
        # episode searches. Query each relevant section using its ordinary
        # title filter, then verify identity independently of title text.
        params = {
            "type": str(type_id), "title": entry["title"],
            "includeGuids": "1", "X-Plex-Container-Size": "100",
        }
        found: list[dict[str, Any]] = []
        try:
            async with asyncio.timeout(12):
                sections = await self._library_sections()
                for section in sections:
                    if section["type"] != section_type:
                        continue
                    result = await self._catalog_request(
                        f"/library/sections/{section['key']}/all", params
                    )
                    found.extend(self._verified_copies(
                        entry, result.get("Metadata"), str(section.get("title") or "")
                    ))
                # Compatibility fallback for servers that do not expose
                # section enumeration or return no verified section results.
                if not found:
                    for query in (params, {**params, "title": "=" + entry["title"]}):
                        result = await self._catalog_request("/library/all", query)
                        found.extend(self._verified_copies(entry, result.get("Metadata")))
                        if found:
                            break
        except TimeoutError:
            # Keep verified copies from completed sections; never block
            # existing playable copies because another section was slow.
            pass
        unique = {}
        for copy in found:
            key = (copy["server_id"], copy["rating_key"], copy["media_index"])
            unique.setdefault(key, copy)
        return list(unique.values())

    def _verified_copies(
        self, entry: Mapping[str, Any], metadata: Any, library_title: str = "",
    ) -> list[dict[str, Any]]:
        if not isinstance(metadata, list):
            return []
        found = []
        for row in metadata[:100]:
            if (not isinstance(row, dict)
                    or row.get("type", entry.get("kind")) != entry.get("kind")
                    or not _identity_matches(entry, row)):
                continue
            rating = row.get("ratingKey")
            if not rating:
                continue
            source_id = self.server_id or entry.get("server_id", "")
            if not source_id:
                continue
            media = row.get("Media") or []
            if not isinstance(media, list):
                continue
            for media_index, version in enumerate(media[:10]):
                if not isinstance(version, dict):
                    continue
                resolution = _height(version.get("height")) or _height(version.get("videoResolution"))
                kbps = version.get("bitrate") or 0
                try:
                    kbps = int(kbps)
                except (TypeError, ValueError):
                    kbps = 0
                found.append({
                    "server_id": str(source_id),
                    "rating_key": str(rating),
                    # The search row has already been verified by immutable GUID
                    # (or strong show+episode identity). Carry the verified
                    # source identity forward for copy selection.
                    "guid": str(entry.get("guid") or row.get("guid") or ""),
                    "library_title": str(row.get("librarySectionTitle") or library_title),
                    "height": resolution,
                    "bitrate_kbps": max(0, kbps),
                    "video_codec": str(version.get("videoCodec") or ""),
                    "media_index": media_index,
                    "media_id": str(version.get("id") or ""),
                    "thumb_path": str(row.get("thumb") or ""),
                })
        return found
