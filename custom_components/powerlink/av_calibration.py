"""Local, on-demand analysis of PowerPlay's 60 Hz timing ruler.

No HA imports, no new Python dependency, no recording retention or idle work.
All times refer to the container's presentation timeline, not frame numbers.
"""
from __future__ import annotations

import array
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

MAX_UPLOAD = 250 * 1024 * 1024
MAX_SECONDS = 45
MAX_DELAY = 1000
WIDTH = 128
HEIGHT = 8
SAMPLE_RATE = 48000
MODES = ("pcm", "pro_logic")


class CalibrationError(ValueError):
    """A recording could not produce a defensible measurement."""


@dataclass(frozen=True)
class Ruler:
    zero_x: float
    edge_x: float
    y: float

    def validate(self):
        span = self.edge_x - self.zero_x
        if not all(math.isfinite(x) for x in (self.zero_x, self.edge_x, self.y)):
            raise CalibrationError("Invalid ruler coordinates")
        if not 0.018 <= span <= 0.15 or not 0.025 <= self.y <= 0.975:
            raise CalibrationError("Select zero and the green zone's right edge, on the same ruler row")
        if self.zero_x - span < 0 or self.edge_x > 1:
            raise CalibrationError("Keep both sides of the ruler visible")
        return self

    def filter(self):
        span = self.edge_x - self.zero_x
        return (
            f"crop=w=iw*{2*span:.9f}:h=ih*0.018:"
            f"x=iw*{self.zero_x-span:.9f}:y=ih*{self.y-0.009:.9f}:exact=1,"
            f"scale={WIDTH}:{HEIGHT}:flags=area,format=rgb24,showinfo"
        )


def _run(args, *, timeout=90, stdout=None, stderr=None):
    try:
        return subprocess.run(args, check=True, timeout=timeout,
                              stdout=stdout if stdout is not None else subprocess.PIPE,
                              stderr=stderr if stderr is not None else subprocess.PIPE)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CalibrationError("Could not decode recording. Use an original MOV or MP4 with audio.") from exc


def _probe(path):
    data = json.loads(_run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-f", "mov", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate",
        "-of", "json", str(path),
    ], timeout=20).stdout)
    try:
        duration = float(data["format"]["duration"])
        video = next(s for s in data["streams"] if s["codec_type"] == "video")
        next(s for s in data["streams"] if s["codec_type"] == "audio")
        n, d = map(int, video["avg_frame_rate"].split("/"))
        fps = n / d
        if not 9 <= duration <= MAX_SECONDS or not 24 <= fps <= 300:
            raise CalibrationError("Use a 12–30 second original real-time recording (24–240 FPS)")
        if video["width"] * video["height"] > 4096 * 2160:
            raise CalibrationError("Record at 1080p if possible; at most 4K is supported")
    except (KeyError, StopIteration, TypeError, ZeroDivisionError, ValueError) as exc:
        if isinstance(exc, CalibrationError):
            raise
        raise CalibrationError("Recording must contain real-time video and an audio track") from exc
    return fps


def _cursor_x(frame, white_counts=None):
    counts = [0] * WIDTH
    for i in range(0, len(frame), 3):
        r, g, b = frame[i:i+3]
        if white_counts is not None and min(r,g,b) > 145 and max(r,g,b)-min(r,g,b) < 50:
            white_counts[(i//3) % WIDTH] += 1
        if r > 125 and g > 95 and r > 1.05*g and g > 1.22*b and r-b > 45:
            counts[(i//3) % WIDTH] += 1
    peak = max(counts)
    if peak < 2:
        return None
    indices = [i for i, count in enumerate(counts) if count >= max(2, peak * .45)]
    if len(indices) > WIDTH // 4 or indices[-1] - indices[0] > WIDTH // 4:
        return None
    total = sum(counts[i] for i in indices)
    return sum((i+.5)*counts[i] for i in indices)/total - WIDTH/2


def _refine_zero(counts, frames):
    # The clicked point is only an approximate location. The stationary white
    # zero line is present in nearly every frame; refine its center locally
    # so a small tap error on an iPhone does not become a large delay error.
    search = range(WIDTH//2-14, WIDTH//2+15)
    peak = max(counts[i] for i in search)
    if peak < frames*HEIGHT*.30:
        raise CalibrationError("Could not isolate the white zero line. Select a clear point above the horizontal ticks.")
    candidates = [i for i in search if counts[i] >= peak*.65]
    if candidates[-1]-candidates[0] > 7 or candidates[0] == search.start or candidates[-1] == search.stop-1:
        raise CalibrationError("Zero line is ambiguous. Tap the white line above the horizontal ticks and retry.")
    return sum((i+.5-WIDTH/2)*counts[i] for i in candidates)/sum(counts[i] for i in candidates)


def visual_crossings(samples):
    """Find monotonic gold cursor passes through the user-selected zero line."""
    runs, active = [], []
    for t, x in samples:
        if x is None:
            if active:
                runs.append(active)
                active = []
            continue
        if active and (t-active[-1][0] > .13 or x < active[-1][1]-14):
            runs.append(active)
            active = []
        active.append((t, x))
    if active:
        runs.append(active)
    points = []
    for run in runs:
        if len(run) < 5 or min(x for _, x in run) > -12 or max(x for _, x in run) < 12:
            continue
        crossings = []
        for (t0, x0), (t1, x1) in zip(run, run[1:]):
            if x0 < 0 <= x1 and 0 < t1-t0 <= .1:
                crossings.append(t0 + (t1-t0)*(-x0)/(x1-x0))
        if len(crossings) == 1:
            points.append(crossings[0])
    return points


def _audio_pulses(samples):
    """Find the midpoint of 300 ms, 800 Hz tone bursts using narrowband power.

    Midpoint minus half the expected tone length avoids onset-threshold bias.
    """
    window = 480  # 10 ms, exactly eight periods of the reference tone
    step = 240
    cos = [math.cos(2*math.pi*800*i/SAMPLE_RATE) for i in range(window)]
    sin = [math.sin(2*math.pi*800*i/SAMPLE_RATE) for i in range(window)]
    powers = []
    for k in range(0, len(samples)-window+1, step):
        block = samples[k:k+window]
        a = sum(x*y for x, y in zip(block, cos))
        b = sum(x*y for x, y in zip(block, sin))
        powers.append(math.hypot(a,b)/window)
    if len(powers) < 100:
        raise CalibrationError("No usable audio track")
    sorted_p = sorted(powers)
    floor = statistics.median(sorted_p)
    signal = sorted_p[int(.96*(len(sorted_p)-1))]
    if signal < max(20, floor*5):
        raise CalibrationError("800 Hz reference tone is too quiet or obscured by background noise")
    threshold = floor + .28*(signal-floor)
    starts_ends = []
    start = None
    for i, power in enumerate(powers + [0]):
        if power >= threshold:
            if start is None:
                start = i
        elif start is not None:
            if .22 <= (i-start)*step/SAMPLE_RATE <= .38:
                starts_ends.append((start, i))
            start = None
    return [((a+b-1)*step/2+window/2)/SAMPLE_RATE-.15 for a,b in starts_ends]


@dataclass(frozen=True)
class Measurement:
    audio_late_ms: float
    correction_ms: int
    current_delay_ms: int
    recommended_delay_ms: int
    pulses: int
    jitter_ms: float
    uncertainty_ms: float
    recording_fps: float
    within_uncertainty: bool

    def as_dict(self):
        return asdict(self)


def _check_period(points):
    intervals = [b-a for a,b in zip(points, points[1:])]
    # A missed pulse is OK; a slow-motion export, playback speed change, or
    # unrelated periodic noise is not. Do not infer/undo timeline transforms.
    if not intervals or not any(abs(d-4) <= .13 for d in intervals) or any(abs(d-4*round(d/4)) > .13 or d < 3.8 for d in intervals):
        raise CalibrationError("Reference pulses are not four seconds apart. Upload the unedited real-time original.")


def measure(visual, audio, fps, current_delay_ms, camera_bias_ms=0.0):
    if type(current_delay_ms) is not int or abs(current_delay_ms) > MAX_DELAY:
        raise CalibrationError("Current PowerPlay preview must be within ±1000 ms")
    if not math.isfinite(camera_bias_ms) or abs(camera_bias_ms) > 200:
        raise CalibrationError("Camera bias must be within ±200 ms")
    if len(visual) < 3 or len(audio) < 3:
        raise CalibrationError("Need at least three complete cursor crossings and tones; record 15–25 seconds")
    _check_period(visual)
    _check_period(audio)
    offsets = []
    used = set()
    for v in visual:
        i = min(range(len(audio)), key=lambda i: abs(audio[i]-v))
        if i not in used and abs(audio[i]-v) <= 1.25:
            used.add(i)
            offsets.append((audio[i]-v)*1000-camera_bias_ms)
    if len(offsets) < 3:
        raise CalibrationError("Could not match enough reference tones to the visual ruler")
    center = statistics.median(offsets)
    jitter = max(abs(x-center) for x in offsets)
    if jitter > 25:
        raise CalibrationError("Measurements disagree by more than 25 ms. Keep the camera still and retry.")
    correction = round(-center)
    target = current_delay_ms+correction
    if abs(target) > MAX_DELAY:
        raise CalibrationError("Recommended delay exceeds PowerPlay's ±1000 ms range")
    uncertainty = math.ceil(1000/60/2 + 1000/fps/2 + 5 + jitter)
    return Measurement(round(center,1), correction, current_delay_ms, target,
                       len(offsets), round(jitter,1), uncertainty, round(fps,2),
                       abs(center) <= uncertainty)


def analyze_recording(path: Path, ruler: Ruler, current_delay_ms: int,
                      camera_bias_ms: float = 0.0) -> Measurement:
    """Analyze in an executor; bounded disk, decoding time and no internet protocols."""
    ruler.validate()
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise CalibrationError("FFmpeg and FFprobe must be installed in the Home Assistant container")
    fps = _probe(path)
    # Preserve shared stream timestamps, including an audio track that starts
    # after the video; resample to the common zero and pad its initial silence.
    prefix = ["ffmpeg", "-nostdin", "-hide_banner", "-y", "-protocol_whitelist",
              "file,pipe", "-copyts", "-start_at_zero", "-threads", "1",
              "-f", "mov", "-i", str(path), "-t", str(MAX_SECONDS)]
    with tempfile.TemporaryDirectory(prefix="powerlink-analysis-") as temp:
        temp = Path(temp)
        raw = temp/"cursor.rgb"
        log = temp/"frames.log"
        with log.open("wb") as err:
            _run(prefix + ["-an", "-sn", "-dn", "-map", "0:v:0",
                 "-filter_threads", "1", "-vf", ruler.filter(), "-fps_mode", "passthrough",
                 "-c:v", "rawvideo", "-threads", "1", "-fs", str((MAX_SECONDS*300+2)*WIDTH*HEIGHT*3), "-f", "rawvideo", str(raw)], stderr=err)
        ticks = []
        for line in log.read_text(errors="replace").splitlines():
            match = re.search(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-+\d.eE]+)", line)
            if match:
                ticks.append(float(match.group(1)))
        if not ticks or len(ticks) > MAX_SECONDS*300+1 or raw.stat().st_size != len(ticks)*WIDTH*HEIGHT*3:
            raise CalibrationError("Video frame timestamps could not be matched")
        if any(b <= a for a,b in zip(ticks, ticks[1:])):
            raise CalibrationError("Video timestamps are not strictly increasing")
        counts = [0]*WIDTH
        with raw.open("rb") as stream:
            samples = [(t, _cursor_x(stream.read(WIDTH*HEIGHT*3),counts)) for t in ticks]
        zero = _refine_zero(counts, len(ticks))
        points = visual_crossings((t, x-zero if x is not None else None) for t,x in samples)
        pcm = _run(prefix + ["-loglevel", "error", "-vn", "-sn", "-dn", "-map", "0:a:0",
                   "-af", "aresample=48000:async=1:first_pts=0", "-ac", "1", "-ar", str(SAMPLE_RATE),
                   "-fs", str((MAX_SECONDS+1)*SAMPLE_RATE*2), "-f", "s16le", "pipe:1"]).stdout
        samples = array.array("h")
        samples.frombytes(pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        return measure(points, _audio_pulses(samples), fps, current_delay_ms, camera_bias_ms)
