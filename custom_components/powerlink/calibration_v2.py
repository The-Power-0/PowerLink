"""Automatic optical calibration, protocol 2. No new HA dependencies.

The reference is a rectangular white fiducial around a dark moat and a large
flashing rectangle, with an aperiodic dual-tone signature. All measurements
use decoded presentation timestamps, never frame index or advertised FPS.
"""
from __future__ import annotations

import array
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

from .av_calibration import CalibrationError, MAX_SECONDS, MAX_DELAY, SAMPLE_RATE, Measurement

SIZE = 160
FRAME_BYTES = SIZE*SIZE
PERIOD = 30
REFERENCE = tuple(i/60 for i in (60, 141, 264, 360, 510, 618, 690, 831, 942, 1026,
                                  1170, 1260, 1392, 1494, 1656, 1740))
PULSE = .2
MIN_MATCH = 5
MAX_FPS = 300
# Use a lookup table and C-level bytes.translate for binary segmentation.
MASKS = tuple(bytes(int(i >= threshold) for i in range(256)) for threshold in (170, 125, 90))


def _run(args, *, timeout=90, stderr=None):
    try:
        return subprocess.run(args, check=True, timeout=timeout, stdout=subprocess.PIPE,
                              stderr=stderr if stderr is not None else subprocess.PIPE)
    except subprocess.TimeoutExpired as exc:
        raise CalibrationError("Recording analysis timed out. Try a shorter 1080p 60 FPS recording.") from exc
    except OSError as exc:
        raise CalibrationError("Home Assistant could not start FFmpeg/FFprobe.") from exc
    except subprocess.CalledProcessError as exc:
        raise CalibrationError("FFmpeg could not decode this recording. Confirm it plays normally and the container supports its video/audio codecs; try an original 1080p MOV or MP4.") from exc


def _at(frame, corners, x, y):
    # Bilinear quadrilateral mapping is sufficient for the broad interior
    # sample regions (we never infer fine spatial timing from a marker).
    tl,tr,br,bl = corners
    u = (1-y)*((1-x)*tl[0]+x*tr[0])+y*((1-x)*bl[0]+x*br[0])
    v = (1-y)*((1-x)*tl[1]+x*tr[1])+y*((1-x)*bl[1]+x*br[1])
    return frame[round(v)*SIZE+round(u)]


def _signal(frame, corners):
    border = [_at(frame,corners,x,y) for p in (.16,.32,.5,.68,.84)
              for x,y in ((p,.035),(p,.965),(.025,p),(.975,p))]
    moat = [_at(frame,corners,x,y) for x in (.12,.88) for y in (.32,.5,.68)]
    white, black = statistics.median(border), statistics.median(moat)
    if white-black < 48 or sum(v > black+(white-black)*.55 for v in border) < 15:
        return None
    region = [_at(frame,corners,x,y) for x in (.34,.42,.5,.58,.66)
              for y in (.34,.42,.5,.58,.66)]
    level = (statistics.median(region)-black)/(white-black)
    # A specular reflection or partial obstruction is not a valid flash.
    if level >= .55 and sum(v > black+(white-black)*.45 for v in region) < 19:
        return None
    return level


def _locate(frame):
    """Find an isolated bright closed outline, tolerate modest perspective."""
    for table in MASKS:
        mask = bytearray(frame.translate(table))
        candidates = []
        start = mask.find(b"\x01")
        while start >= 0:
            mask[start] = 0
            pending = [start]
            count = 0
            left = right = start % SIZE
            top = bottom = start // SIZE
            tl=tr=br=bl=(left,top)
            while pending:
                index=pending.pop()
                x,y=index%SIZE,index//SIZE
                count+=1
                left=min(left,x); right=max(right,x); top=min(top,y); bottom=max(bottom,y)
                if x+y < sum(tl): tl=(x,y)
                if x-y > tr[0]-tr[1]: tr=(x,y)
                if x+y > sum(br): br=(x,y)
                if x-y < bl[0]-bl[1]: bl=(x,y)
                for j in (index-1 if x else -1, index+1 if x<SIZE-1 else -1,
                          index-SIZE if y else -1, index+SIZE if y<SIZE-1 else -1):
                    if j >= 0 and mask[j]:
                        mask[j]=0
                        pending.append(j)
            w,h=right-left+1,bottom-top+1
            if min(w,h)>=22 and max(w,h)>=46 and .08 <= count/(w*h) <= .65:
                corners=(tl,tr,br,bl)
                # Reject thin lines, merged bright regions and clipped rings.
                area=abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(corners,corners[1:]+corners[:1])))/2
                if area >= .60*w*h and _signal(frame,corners) is not None:
                    candidates.append((area,corners))
            start=mask.find(b"\x01", start+1)
        if candidates:
            candidates.sort(reverse=True)
            if len(candidates)>1 and candidates[1][0]>.65*candidates[0][0]:
                return None
            return candidates[0][1]
    return None


def visual_events(frames):
    corners=None
    last_scan=-10
    previous=None
    rise=None
    points=[]
    visible=total=0
    for t,frame in frames:
        total+=1
        # Reacquire periodically, and immediately if the camera moved. If
        # a frame is unclear, do not bridge its timing with interpolation.
        level=_signal(frame,corners) if corners else None
        if t-last_scan>=.24 or (level is None and t-last_scan>=.08):
            found=_locate(frame)
            last_scan=t
            corners=found
            level=_signal(frame,corners) if corners else None
        if level is None:
            previous=rise=None
            continue
        visible+=1
        lit=level>=.5
        if previous is not None:
            last_t,last_lit=previous
            if not 0<t-last_t<=.12:
                rise=None
            elif lit and not last_lit:
                rise=(last_t+t)/2
            elif not lit and last_lit and rise is not None:
                fall=(last_t+t)/2
                if .105<=fall-rise<=.295:
                    points.append((rise+fall)/2-PULSE/2)
                rise=None
        previous=(t,lit)
    if not total or visible/total<.65:
        raise CalibrationError("Could not track the white outline. Fill the frame with the entire outline, avoid glare and record from a steady position.")
    return points


def audio_events(samples):
    window,step=480,240
    # Two simultaneous frequency bands: unrelated room noise or a single
    # narrowband tone is unlikely to match both and the optical signature.
    basis=[([math.cos(2*math.pi*f*i/SAMPLE_RATE) for i in range(window)],
            [math.sin(2*math.pi*f*i/SAMPLE_RATE) for i in range(window)]) for f in (800,1400)]
    powers=[]
    for k in range(0,len(samples)-window+1,step):
        block=samples[k:k+window]
        powers.append(min(math.hypot(sum(x*y for x,y in zip(block,c)),
                                     sum(x*y for x,y in zip(block,s)))/window for c,s in basis))
    if len(powers)<100:
        raise CalibrationError("No usable audio track")
    ordered=sorted(powers)
    floor=statistics.median(ordered)
    signal=ordered[int(.95*(len(ordered)-1))]
    if signal<max(12,floor*4):
        raise CalibrationError("Reference chirps are too quiet or obscured. Turn up TV volume and keep the phone microphone clear.")
    threshold=floor+.23*(signal-floor)
    runs=[]
    start=None
    for i,p in enumerate(powers+[0]):
        if p>=threshold:
            if start is None: start=i
        elif start is not None:
            # Merge short dropouts (e.g. microphone AGC).
            if runs and start-runs[-1][1]<=4:
                runs[-1]=(runs[-1][0],i)
            else:
                runs.append((start,i))
            start=None
    return [((a+b-1)*step/2+window/2)/SAMPLE_RATE-PULSE/2
            for a,b in runs if .115 <= (b-a)*step/SAMPLE_RATE <= .31]


def _signature(points, label):
    """Match pulse times to absolute phase of the repeating reference.

    Each hypothesis proposes one reference index for one observed onset.
    Fit a shared phase, permit missed/extra events, reject competing phases.
    Phase is determined independently for sound and picture, not by nearest
    neighbour across streams (which is ambiguous near a one-second delay).
    """
    if len(points)<MIN_MATCH:
        raise CalibrationError(f"Only {len(points)} complete {label} pulses found. Record 15–25 seconds in normal real time (60 FPS recommended).")
    if len(points)>70:
        raise CalibrationError(f"Too many unrelated {label} pulses; record the Auto Sync 2 test only.")
    candidates={}
    ref=[(cycle*PERIOD+t,i) for cycle in range(-3,4) for i,t in enumerate(REFERENCE)]
    for observed in points:
        for expected in REFERENCE:
            origin=(observed-expected)%PERIOD
            def matches(phase):
                found={}
                for p in points:
                    target,index=min(ref,key=lambda r:abs(p-phase-r[0]))
                    error=p-phase-target
                    if abs(error)<=.080:
                        key=round((target-REFERENCE[index])/PERIOD)*len(REFERENCE)+index
                        if key not in found or abs(error)<abs(found[key][1]):
                            found[key]=(p,error)
                return found
            found=matches(origin)
            if len(found)<MIN_MATCH: continue
            origin=(origin+statistics.median(err for _,err in found.values()))%PERIOD
            found=matches(origin)
            if len(found)<MIN_MATCH: continue
            # Equivalent phases close to 0/30 represent the same solution.
            key=tuple(sorted((idx%len(REFERENCE),round(p,4)) for idx,(p,_) in found.items()))
            score=(len(found),-sum(abs(err) for _,err in found.values()))
            if key not in candidates or score>candidates[key][0]:
                candidates[key]=(score,found,origin)
    if not candidates:
        raise CalibrationError(f"The {label} pulse pattern does not match Auto Sync 2 in real time. Use PowerPlay 2.4+ and upload the original, not a slowed-down export.")
    ordered=sorted(candidates.values(),key=lambda x:x[0],reverse=True)
    best,found,origin=ordered[0]
    if best[0]<max(MIN_MATCH,math.ceil(len(points)*.65)):
        raise CalibrationError(f"Too many unmatched {label} events. Record only the white-outline timing test.")
    for score,_,other in ordered[1:]:
        phase_diff=abs((origin-other+PERIOD/2)%PERIOD-PERIOD/2)
        if score[0]>=best[0]-1 and phase_diff>.12:
            raise CalibrationError(f"Ambiguous {label} pulse signature. Record a few more seconds.")
    return found


def measure_auto(visual,audio,fps,current_delay_ms,camera_bias_ms=0):
    if type(current_delay_ms) is not int or abs(current_delay_ms)>MAX_DELAY:
        raise CalibrationError("Current PowerPlay preview must be within ±1000 ms")
    if not math.isfinite(camera_bias_ms) or abs(camera_bias_ms)>200:
        raise CalibrationError("Camera bias must be within ±200 ms")
    v,a=_signature(visual,"visual"),_signature(audio,"audio")
    offsets=[]
    for index,(t,_) in v.items():
        # Match ID, including across a loop boundary.
        matches=[p for j,(p,_) in a.items() if j%len(REFERENCE)==index%len(REFERENCE) and abs(p-t)<=1.25]
        if len(matches)==1:
            offsets.append((t,(matches[0]-t)*1000-camera_bias_ms))
    if len(offsets)<MIN_MATCH:
        raise CalibrationError("Not enough matching audio and visual pulses. Record a longer real-time clip with sound.")
    offsets.sort()
    center=statistics.median(x for _,x in offsets)
    mad=statistics.median(abs(x-center) for _,x in offsets)
    keep=[(t,x) for t,x in offsets if abs(x-center)<=max(25,3*mad)]
    if len(keep)<MIN_MATCH or len(keep)<math.ceil(.8*len(offsets)):
        raise CalibrationError("Audio/video measurements disagree. Keep the camera still and retry.")
    center=statistics.median(x for _,x in keep)
    jitter=max(abs(x-center) for _,x in keep)
    if jitter>25:
        raise CalibrationError("Timing is unstable across pulses. Try another recording.")
    # Reject a timeline with a changing offset instead of averaging drift.
    if len(keep)>=6:
        half=len(keep)//2
        if abs(statistics.median(x for _,x in keep[:half])-statistics.median(x for _,x in keep[-half:]))>22:
            raise CalibrationError("Audio/video timing drifts during the recording. Use an unedited real-time original.")
    uncertainty=math.ceil(1000/60/2+1000/fps/2+5+jitter)
    correction=0 if abs(center)<=uncertainty else round(-center)
    target=current_delay_ms+correction
    if abs(target)>MAX_DELAY:
        raise CalibrationError("Recommended delay exceeds PowerPlay's ±1000 ms range")
    return Measurement(round(center,1),correction,current_delay_ms,target,len(keep),
                       round(jitter,1),uncertainty,round(fps,2),abs(center)<=uncertainty)


def analyze_auto(path:Path,current_delay_ms:int,camera_bias_ms:float=0):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise CalibrationError("FFmpeg and FFprobe must be installed in the Home Assistant container")
    try:
        meta=json.loads(_run(["ffprobe","-v","error","-protocol_whitelist","file,pipe",
            "-f","mov","-show_entries","format=duration:stream=codec_type,width,height",
            "-of","json",str(path)],timeout=20).stdout)
        duration=float(meta["format"]["duration"])
        video=next(s for s in meta["streams"] if s["codec_type"]=="video")
        next(s for s in meta["streams"] if s["codec_type"]=="audio")
    except CalibrationError:
        raise
    except (KeyError,StopIteration,TypeError,ValueError) as exc:
        raise CalibrationError("Use an original MOV or MP4 with both video and microphone audio.") from exc
    if not math.isfinite(duration) or not 6<=duration<=MAX_SECONDS:
        raise CalibrationError("Record 15–25 seconds in real time (maximum 45 seconds).")
    if video["width"]*video["height"]>4096*2160:
        raise CalibrationError("Record at 1080p if possible; at most 4K is supported.")
    prefix=["ffmpeg","-nostdin","-hide_banner","-y","-protocol_whitelist","file,pipe",
            "-copyts","-start_at_zero","-threads","1","-f","mov","-i",str(path),"-t",str(MAX_SECONDS)]
    with tempfile.TemporaryDirectory(prefix="powerlink-auto-sync-") as folder:
        raw,log=Path(folder)/"frames.gray",Path(folder)/"frames.log"
        with log.open("wb") as err:
            _run(prefix+["-an","-sn","-dn","-map","0:v:0","-filter_threads","1","-vf",
                 f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease:flags=area,pad={SIZE}:{SIZE}:(ow-iw)/2:(oh-ih)/2:black,format=gray,showinfo",
                 "-fps_mode","passthrough","-c:v","rawvideo","-threads","1","-fs",
                 str((MAX_SECONDS*MAX_FPS+2)*FRAME_BYTES),"-f","rawvideo",str(raw)],stderr=err)
        ticks=[float(m.group(1)) for m in re.finditer(
            r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-+\d.eE]+)",log.read_text(errors="replace"))]
        if (len(ticks)<2 or len(ticks)>MAX_SECONDS*MAX_FPS+1 or
            raw.stat().st_size!=len(ticks)*FRAME_BYTES or
            any(not math.isfinite(t) for t in ticks) or any(b<=a for a,b in zip(ticks,ticks[1:]))):
            raise CalibrationError("Video timestamps are missing or invalid. Export the unmodified original recording.")
        fps=1/statistics.median(b-a for a,b in zip(ticks,ticks[1:]))
        if not 20<=fps<=MAX_FPS+1:
            raise CalibrationError("Record at 30–240 FPS in real time.")
        with raw.open("rb") as stream:
            visual=visual_events((t,stream.read(FRAME_BYTES)) for t in ticks)
        pcm=_run(prefix+["-loglevel","error","-vn","-sn","-dn","-map","0:a:0",
            "-af","aresample=48000:async=1:first_pts=0","-ac","1","-ar",str(SAMPLE_RATE),
            "-fs",str((MAX_SECONDS+1)*SAMPLE_RATE*2),"-f","s16le","pipe:1"]).stdout
        samples=array.array("h")
        samples.frombytes(pcm)
        if sys.byteorder!="little": samples.byteswap()
        return measure_auto(visual,audio_events(samples),fps,current_delay_ms,camera_bias_ms)
