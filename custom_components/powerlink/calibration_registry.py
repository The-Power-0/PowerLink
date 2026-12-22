"""Ephemeral, pairing-scoped calibration proposals."""
import asyncio
import secrets
import time
from .av_calibration import CalibrationError

TTL = 1800


class CalibrationRegistry:
    """Short-lived previews, keyed by registered device, mode and pairing."""
    def __init__(self):
        self.lock = asyncio.Lock()
        self.results = {}

    def prune(self):
        now = time.monotonic()
        self.results = {k: row for k, row in self.results.items() if row["expires"] > now}

    def record(self, device, mode, pairing, measurement):
        self.prune()
        if len(self.results) >= 100:
            self.results.pop(next(iter(self.results)))
        result_id = secrets.token_urlsafe(24)
        self.results[result_id] = {
            "device": device, "mode": mode, "pairing": pairing,
            "expires": time.monotonic()+TTL, "published": False,
            "measurement": measurement,
        }
        return result_id

    def publish(self, result_id, controller):
        self.prune()
        row = self.results.get(result_id)
        if row is None or row["device"] not in controller.devices:
            raise CalibrationError("That measurement has expired; upload a new recording")
        if not row["pairing"] or row["pairing"] != controller.app_pairings.token_digests.get(row["device"]):
            raise CalibrationError("Pair this Fire Stick first, then record a new calibration")
        for other in self.results.values():
            if (other["device"], other["mode"]) == (row["device"], row["mode"]):
                other["published"] = False
        row["published"] = True

    def preview(self, source, mode, pairing):
        self.prune()
        for row in self.results.values():
            if (row["device"], row["mode"], row["pairing"], row["published"]) == (source, mode, pairing, True):
                return row["measurement"]
        return None


