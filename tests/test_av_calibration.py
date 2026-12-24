"""Calibration math, isolation and end-to-end decoding (no HA dependency)."""
import importlib
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "powerlink"
pkg = types.ModuleType("powerlink_calibration_tests")
pkg.__path__ = [str(ROOT)]
sys.modules.setdefault(pkg.__name__, pkg)
av = importlib.import_module(pkg.__name__ + ".av_calibration")
registry_module = importlib.import_module(pkg.__name__ + ".calibration_registry")


class CalibrationTests(unittest.TestCase):
    def test_sign_baseline_and_bias(self):
        v = [2, 6, 10, 14]
        for measured in (.125, -.075):
            m = av.measure(v, [t+measured for t in v], 60, 40)
            self.assertEqual(m.correction_ms, round(-measured*1000))
            self.assertEqual(m.recommended_delay_ms, 40+round(-measured*1000))
        m = av.measure(v, [t+.125 for t in v], 240, 40, 25)
        self.assertEqual(m.recommended_delay_ms, -60)

    def test_rejects_slow_exports_insufficient_pulses_jitter_and_out_of_range(self):
        for v,a in [
            ([2, 18, 34], [2.2, 18.2, 34.2]),
            ([2, 6], [2.1, 6.1]),
            ([2, 6, 10], [2.1, 6.2, 10.1]),
            ([2, 6, 10], [1, 5, 9]),
        ]:
            with self.assertRaises(av.CalibrationError):
                av.measure(v,a,60,100)

    def test_ruler_rejects_bad_coordinates_and_ambiguous_white_line(self):
        for ruler in [av.Ruler(.5,.5,.5),av.Ruler(float("nan"),.56,.5),av.Ruler(.03,.1,.5)]:
            with self.assertRaises(av.CalibrationError):
                ruler.validate()
        with self.assertRaises(av.CalibrationError):
            av._refine_zero([0]*av.WIDTH,100)
        counts=[0]*av.WIDTH
        counts[67]=800; counts[68]=800
        self.assertEqual(av._refine_zero(counts,100),4)

    def test_deferred_job_is_owner_scoped_and_expires(self):
        registry=registry_module.CalibrationRegistry()
        job=registry.begin_job("admin-a")
        self.assertEqual(registry.job_status(job,"admin-a"),{"status":"processing"})
        self.assertIsNone(registry.job_status(job,"admin-b"))
        registry.finish_job(job,result={"result_id":"preview"})
        self.assertEqual(registry.job_status(job,"admin-a"),
                         {"status":"complete","result":{"result_id":"preview"}})
        second=registry.begin_job("admin-a")
        registry.finish_job(second,error="decode failed")
        self.assertEqual(registry.job_status(second,"admin-a"),
                         {"status":"error","error":"decode failed"})
        with patch.object(registry_module.time,"monotonic",return_value=10**12):
            self.assertIsNone(registry.job_status(job,"admin-a"))

    def test_preview_requires_publish_and_current_room_mode_pairing(self):
        registry=registry_module.CalibrationRegistry()
        controller=types.SimpleNamespace(devices={"living": True,"bedroom": True},
            app_pairings=types.SimpleNamespace(token_digests={"living":"abc","bedroom":"def"}))
        m=av.measure([2,6,10],[2.1,6.1,10.1],60,0)
        first=registry.record("living","pcm","abc",m)
        self.assertIsNone(registry.preview("living","pcm","abc"))
        registry.publish(first,controller)
        self.assertEqual(registry.preview("living","pcm","abc"),m)
        for room,mode,token in [("bedroom","pcm","def"),("living","pro_logic","abc"),("living","pcm","changed")]:
            self.assertIsNone(registry.preview(room,mode,token))
        p=registry.record("living","pcm","abc",m)
        registry.publish(p,controller)
        self.assertFalse(registry.results[first]["published"])
        controller.app_pairings.token_digests["living"]="changed"
        with self.assertRaises(av.CalibrationError):
            registry.publish(p,controller)
        with patch.object(registry_module.time,"monotonic",return_value=10**12):
            self.assertIsNone(registry.preview("living","pcm","abc"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg not installed")
class RecordingTests(unittest.TestCase):
    def test_real_time_60_and_240_fps_with_known_signed_audio_shift(self):
        # A 60 Hz reference is observed at either 60 or 240 FPS; the latter
        # repeats display frames, as a phone filming a 60 Hz TV would.
        width,height=480,180
        background=bytearray(bytes((15,22,34))*width*height)
        for y in range(55,100):
            for x in range(240,273):
                i=(y*width+x)*3
                background[i:i+3]=bytes((38,90,78) if x>241 else (255,255,255))
        with tempfile.TemporaryDirectory() as folder:
            video=Path(folder)/"ruler.mp4"
            command=["ffmpeg","-v","error","-y","-f","rawvideo","-pixel_format","rgb24",
                "-video_size",f"{width}x{height}","-framerate","60","-i","-",
                "-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p",str(video)]
            with subprocess.Popen(command,stdin=subprocess.PIPE) as proc:
                for i in range(60*14):
                    frame=bytearray(background)
                    x=round(240+(i%240-120)*1.75)
                    for y in range(55,100):
                        for xx in range(x-1,x+2):
                            pos=(y*width+xx)*3
                            frame[pos:pos+3]=bytes((250,204,91))
                    proc.stdin.write(frame)
                proc.stdin.close()
                self.assertEqual(proc.wait(),0)
            for fps,shift in [(60,-.075),(240,.137)]:
                capture=Path(folder)/f"capture-{fps}.mp4"
                phase=f"mod(t,4)-({2+shift})"
                tone=f"sin(2*PI*800*t)*between({phase},0,0.3)*0.15"
                subprocess.run(["ffmpeg","-v","error","-y","-i",str(video),"-f","lavfi",
                    "-i",f"aevalsrc=exprs='{tone}':s=48000:d=14","-vf",f"fps={fps}",
                    "-c:v","libx264","-preset","ultrafast","-c:a","aac","-shortest",str(capture)],check=True)
                result=av.analyze_recording(capture,av.Ruler(.5,272/480,.42),40)
                self.assertEqual(result.recording_fps,fps)
                self.assertGreaterEqual(result.pulses,3)
                self.assertLessEqual(abs(result.audio_late_ms-shift*1000),20)
                self.assertLessEqual(abs(result.recommended_delay_ms-(40-shift*1000)),20)


if __name__=="__main__":
    unittest.main()

