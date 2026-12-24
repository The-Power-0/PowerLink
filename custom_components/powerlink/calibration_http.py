"""Administrator-only recording analysis and paired-device preview delivery."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import shutil
import tempfile

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS_USER

from .av_calibration import (
    CalibrationError, MAX_UPLOAD, MODES, Ruler, analyze_recording,
)
from .calibration_v2 import analyze_auto
from .const import DOMAIN
from .http import _app_identity, _read_bounded_json

HEADERS = {"Cache-Control": "no-store"}
_LOGGER = logging.getLogger(__name__)


def _controller(request):
    controller = request.app["hass"].data.get(DOMAIN)
    if controller is None:
        raise web.HTTPServiceUnavailable(text="Configure PowerLink first")
    return controller


def _admin(request):
    user = request.get(KEY_HASS_USER)
    if user is None or not user.is_admin:
        raise web.HTTPForbidden(text="Administrator access required")
    return _controller(request)


async def _analyze(hass, path, ruler, current, bias):
    # Cancellation of a browser request must not free the job lock or remove
    # the temporary input until the executor's bounded decoder has finished.
    job = (hass.async_add_executor_job(analyze_auto, path, current, bias) if ruler is None
           else hass.async_add_executor_job(analyze_recording, path, ruler, current, bias))
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        try:
            await asyncio.shield(job)
        except Exception:
            pass
        raise


async def _finish_analysis(hass, registry, job_id, directory, path,
                           device, mode, pairing, ruler, current, bias):
    """Own the temporary upload and exclusive lock after the POST returns."""
    result, error = None, None
    try:
        measurement = await _analyze(hass, path, ruler, current, bias)
        result_id = registry.record(device, mode, pairing, measurement)
        result = {"result_id": result_id, **measurement.as_dict()}
    except CalibrationError as exc:
        error = str(exc)
    except asyncio.CancelledError:
        error = "Analysis was interrupted by Home Assistant shutdown."
        raise
    except Exception:
        _LOGGER.exception("PowerLink calibration analysis failed")
        error = "Unexpected analysis error. See the Home Assistant logs."
    finally:
        try:
            await hass.async_add_executor_job(shutil.rmtree, directory)
        except asyncio.CancelledError:
            error = "Analysis was interrupted during cleanup by Home Assistant shutdown."
            raise
        except Exception:
            _LOGGER.exception("Could not remove PowerLink calibration upload")
            error = "Analysis could not clean up its temporary recording. See the Home Assistant logs."
        finally:
            registry.finish_job(job_id, result=result, error=error)
            registry.lock.release()


class CalibrationView(HomeAssistantView):
    url = "/api/powerlink/v1/calibration"
    name = "api:powerlink:calibration"
    requires_auth = True

    def __init__(self, sidebar):
        self.sidebar = sidebar

    async def get(self, request):
        controller = _admin(request)
        return web.json_response({
            "devices": [{"entity_id": entity_id, "name": device.name,
                         "paired": bool(controller.app_pairings.token_digests.get(entity_id))}
                        for entity_id, device in controller.devices.items()],
            "max_upload_bytes": MAX_UPLOAD,
            "protocol": 2,
            "deferred_analysis": True,
            "sidebar_hidden": self.sidebar.hidden,
        }, headers=HEADERS)

    async def post(self, request):
        controller = _admin(request)
        hass = request.app["hass"]
        registry = controller.calibration
        try:
            device, mode = request.query["device"], request.query["mode"]
            if device not in controller.devices or mode not in MODES:
                raise ValueError
            current = int(request.query["current"])
            bias = float(request.query.get("bias", "0"))
            if not -1000 <= current <= 1000 or not -200 <= bias <= 200:
                raise ValueError
            # Keep the v1 API available for older dashboards, but v2 needs no points.
            ruler = None
            if any(k in request.query for k in ("zero_x", "edge_x", "y")):
                ruler = Ruler(float(request.query["zero_x"]), float(request.query["edge_x"]),
                              float(request.query["y"])).validate()
        except (KeyError, ValueError):
            raise web.HTTPBadRequest(text="Invalid device, audio mode or current delay") from None

        if request.content_length is not None and request.content_length > MAX_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=request.content_length)
        if registry.lock.locked():
            raise web.HTTPConflict(text="Another calibration is running; try again when it finishes")
        # The upload request initially owns the lock. Deferred analysis
        # transfers ownership only after the complete upload is on disk.
        await registry.lock.acquire()
        directory = None
        transferred = False
        try:
            pairing = controller.app_pairings.token_digests.get(device)
            directory = await hass.async_add_executor_job(tempfile.mkdtemp, "", "powerlink-upload-")
            path = Path(directory)/"capture.mov"
            stream = await hass.async_add_executor_job(path.open, "wb")
            total = 0
            try:
                async with asyncio.timeout(180):
                    async for chunk in request.content.iter_chunked(256*1024):
                        total += len(chunk)
                        if total > MAX_UPLOAD:
                            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=total)
                        await hass.async_add_executor_job(stream.write, chunk)
            except TimeoutError:
                raise web.HTTPRequestTimeout(text="Upload timed out") from None
            finally:
                await hass.async_add_executor_job(stream.close)
            if total < 1024:
                raise web.HTTPBadRequest(text="Empty or invalid recording")
            if request.query.get("deferred") == "1" and ruler is None:
                job_id = registry.begin_job(request[KEY_HASS_USER].id)
                worker = _finish_analysis(hass, registry, job_id, directory, path,
                                          device, mode, pairing, ruler, current, bias)
                try:
                    hass.async_create_task(worker)
                except Exception:
                    worker.close()
                    registry.finish_job(job_id, error="Could not start analysis.")
                    raise
                transferred = True
                return web.json_response({"job_id": job_id, "status": "processing"},
                                         status=202, headers=HEADERS)
            # Preserve the original synchronous response for older dashboards.
            try:
                measurement = await _analyze(hass, path, ruler, current, bias)
            except CalibrationError as err:
                raise web.HTTPBadRequest(text=str(err)) from None
            result_id = registry.record(device, mode, pairing, measurement)
            return web.json_response({"result_id": result_id, **measurement.as_dict()}, headers=HEADERS)
        finally:
            if not transferred:
                try:
                    if directory is not None:
                        await hass.async_add_executor_job(shutil.rmtree, directory)
                finally:
                    registry.lock.release()


class CalibrationJobView(HomeAssistantView):
    url = "/api/powerlink/v1/calibration/jobs/{job_id}"
    name = "api:powerlink:calibration:job"
    requires_auth = True

    async def get(self, request, job_id):
        controller = _admin(request)
        status = controller.calibration.job_status(job_id, request[KEY_HASS_USER].id)
        if status is None:
            raise web.HTTPNotFound(text="Analysis job expired or unavailable")
        return web.json_response(status, headers=HEADERS)


class CalibrationPublishView(HomeAssistantView):
    url = "/api/powerlink/v1/calibration/publish"
    name = "api:powerlink:calibration:publish"
    requires_auth = True

    async def post(self, request):
        controller = _admin(request)
        payload = await _read_bounded_json(request, 1024)
        result_id = payload.get("result_id")
        if not isinstance(result_id, str):
            raise web.HTTPBadRequest(text="Missing measurement ID")
        try:
            controller.calibration.publish(result_id, controller)
        except CalibrationError as err:
            raise web.HTTPConflict(text=str(err)) from None
        return web.json_response({"published": True}, headers=HEADERS)


class CalibrationAppView(HomeAssistantView):
    url = "/api/powerlink/v1/app/calibration"
    name = "api:powerlink:app:calibration"
    requires_auth = False

    async def post(self, request):
        controller = _controller(request)
        source = _app_identity(request, controller)
        payload = await _read_bounded_json(request, 1024)
        mode = payload.get("mode")
        if mode not in MODES:
            raise web.HTTPBadRequest(text="Invalid audio mode")
        result = controller.calibration.preview(source, mode, controller.app_pairings.token_digests.get(source))
        return web.json_response({
            "available": result is not None, "source_device": source, "mode": mode,
            **(result.as_dict() if result is not None else {}),
        }, headers=HEADERS)

class CalibrationSidebarView(HomeAssistantView):
    url = "/api/powerlink/v1/calibration/sidebar"
    name = "api:powerlink:calibration:sidebar"
    requires_auth = True

    def __init__(self, sidebar):
        self.sidebar = sidebar

    async def post(self, request):
        _admin(request)
        payload = await _read_bounded_json(request, 1024)
        hidden = payload.get("hidden")
        if type(hidden) is not bool:
            raise web.HTTPBadRequest(text="Invalid sidebar visibility")
        await self.sidebar.set_hidden(hidden)
        return web.json_response({"sidebar_hidden": self.sidebar.hidden}, headers=HEADERS)

