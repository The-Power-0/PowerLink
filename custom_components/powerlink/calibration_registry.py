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
        self.jobs = {}

    def prune(self):
        now = time.monotonic()
        self.results = {k: row for k, row in self.results.items() if row["expires"] > now}
        self.jobs = {k: row for k, row in self.jobs.items()
                     if row["status"] == "processing" or row["expires"] > now}

    def begin_job(self, owner):
        """Only an authenticated initiating admin may retrieve the job."""
        self.prune()
        if len(self.jobs) >= 100:
            oldest = next((key for key, row in self.jobs.items()
                           if row["status"] != "processing"), None)
            if oldest is None:
                raise CalibrationError("Too many calibration jobs")
            self.jobs.pop(oldest)
        job_id = secrets.token_urlsafe(24)
        self.jobs[job_id] = {"owner": owner, "status": "processing",
                             "expires": time.monotonic()+TTL}
        return job_id

    def finish_job(self, job_id, *, result=None, error=None):
        row = self.jobs.get(job_id)
        if row is None:
            return
        row.update(status="error" if error is not None else "complete",
                   expires=time.monotonic()+TTL)
        if error is not None:
            row["error"] = error
        else:
            row["result"] = result

    def job_status(self, job_id, owner):
        self.prune()
        row = self.jobs.get(job_id)
        if row is None or row["owner"] != owner:
            return None
        return {key: value for key, value in row.items() if key not in ("owner", "expires")}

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



