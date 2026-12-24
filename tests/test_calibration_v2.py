"""Automatic white-outline detection, signature validation and real decode."""
import importlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT=Path(__file__).resolve().parents[1]/"custom_components"/"powerlink"
pkg=types.ModuleType("powerlink_calibration_v2_tests")
pkg.__path__=[str(ROOT)]
sys.modules.setdefault(pkg.__name__,pkg)
av=importlib.import_module(pkg.__name__+".calibration_v2")


class SignatureTests(unittest.TestCase):
    def test_high_frame_rate_decode_budget_is_bounded(self):
        def video(rate,width=1920,height=1080):
            return {"width":width,"height":height,"avg_frame_rate":rate,"r_frame_rate":rate}
        self.assertGreater(av._decode_timeout(video("240/1"),30),
                           av._decode_timeout(video("60/1"),30))
        self.assertEqual(av._decode_timeout(video("240/1"),45),av.MAX_VIDEO_DECODE_SECONDS)
        self.assertEqual(av._decode_timeout(video("30/1",480,320),15),90)
        self.assertGreater(av._decode_timeout(video("0/0"),30),90)
        self.assertGreaterEqual(av._decode_threads(),1)
        self.assertLessEqual(av._decode_threads(),4)

    def test_signed_offset_missing_pulses_trim_and_extra_noise(self):
        ref=[t-5 for t in av.REFERENCE if 5<t<23]
        for shift in (-.8,-.075,.137,.91):
            v=ref[:3]+ref[4:]
            a=[t+shift for t in ref if t!=ref[5]]+[8.53]
            result=av.measure_auto(v,sorted(a),60,0)
            self.assertAlmostEqual(result.audio_late_ms,shift*1000,places=1)
            self.assertGreaterEqual(result.pulses,5)

    def test_reject_transformed_timeline_wrong_signature_and_drift(self):
        ref=list(av.REFERENCE[:8])
        for v,a in [(ref[:4],ref[:4]),([i*4 for i in range(8)],[i*4+.1 for i in range(8)]),
                    ([t*2 for t in ref],[t*2+.1 for t in ref]),
                    (ref,[t+.02*i for i,t in enumerate(ref)])]:
            with self.assertRaises(av.CalibrationError):
                av.measure_auto(v,a,60,0)

    def test_no_adjustment_within_uncertainty_and_loop_crossing(self):
        v=[t-24 for t in av.REFERENCE if t>24]+[t+6 for t in av.REFERENCE if t<12]
        result=av.measure_auto(v,[t+.008 for t in v],60,55)
        self.assertTrue(result.within_uncertainty)
        self.assertEqual(result.correction_ms,0)
        self.assertEqual(result.recommended_delay_ms,55)

    def test_real_capture_cadence_with_restart_pause(self):
        # Regression from a 30 FPS camera capture: playback restarts about
        # 320 ms late. Retain only the relative event timestamps, not media.
        v=[1.25,3.45,5.15,7.83333325,9.23333325,11.55,12.9,
           14.93333325,16.53333325,19.05,20.85]
        a=[1.185,3.385,5.08,7.785,9.1825,11.5025,12.8525,
           14.9025,16.5025,18.9925,20.795]
        result=av.measure_auto(v,a,30,0)
        self.assertEqual(result.pulses,11)
        self.assertAlmostEqual(result.audio_late_ms,-50.8,places=1)
        self.assertEqual(result.recommended_delay_ms,51)
        self.assertGreaterEqual(result.uncertainty_ms,49)

    def test_two_distinct_loop_pauses_and_missing_event(self):
        v=[t-24 for t in av.REFERENCE if t>24]
        v += [t+6.42 for t in av.REFERENCE]
        v += [t+37.25 for t in av.REFERENCE if t+37.25<45]
        a=[t+.12 for i,t in enumerate(v) if i!=9]
        result=av.measure_auto(v,a,60,0)
        self.assertEqual(result.pulses,len(v)-1)
        self.assertEqual(result.recommended_delay_ms,-120)

    def test_loop_with_inconsistent_audio_offset_is_rejected(self):
        v=[t-20 for t in av.REFERENCE[11:]]
        v += [t+10.32 for t in av.REFERENCE[:6]]
        a=[t-.05 if i<5 else t+.15 for i,t in enumerate(v)]
        with self.assertRaises(av.CalibrationError):
            av.measure_auto(v,a,60,0)

    def test_arbitrary_midcycle_discontinuity_is_rejected(self):
        ref=av.REFERENCE[:11]
        v=[t if i<5 else t+.38 for i,t in enumerate(ref)]
        with self.assertRaises(av.CalibrationError):
            av.measure_auto(v,[t+.08 for t in v],60,0)

    def test_excessive_restart_pause_is_rejected(self):
        v=[t-20 for t in av.REFERENCE[11:]]
        v += [t+14.5 for t in av.REFERENCE[:6]]
        with self.assertRaises(av.CalibrationError):
            av.measure_auto(v,[t+.05 for t in v],60,0)

    def test_single_outlier_does_not_override_consistent_measurements(self):
        v=list(av.REFERENCE[:10])
        a=[t+.12+(.06 if i==3 else 0) for i,t in enumerate(v)]
        result=av.measure_auto(v,a,60,40)
        self.assertEqual(result.recommended_delay_ms,-80)
        self.assertEqual(result.pulses,9)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class DecodeTests(unittest.TestCase):
    def test_original_capture_fps_trim_and_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            for fps,shift in [(30,-.075),(60,.137),(240,.085)]:
                # White outline within a simulated TV, off center on a dark
                # background, with no manual selection and a partial reference.
                path=Path(tmp)/f"capture-{fps}.mp4"
                times=av.REFERENCE[:10]
                flash="+".join(f"between(t,{t},{t+.1999})" for t in times)
                tone="+".join(f"between(t,{t+shift},{t+shift+.2})" for t in times)
                args=["ffmpeg","-v","error","-y","-f","lavfi","-i",
                      "color=c=0x303030:s=320x240:r=60:d=18",
                      "-f","lavfi","-i",f"aevalsrc=exprs='0.1*(sin(2*PI*800*t)+sin(2*PI*1400*t))*({tone})':s=48000:d=18",
                      "-vf",f"drawbox=x=28:y=60:w=264:h=148:color=black:t=fill,drawbox=x=41:y=72:w=235:h=122:color=white:t=9,drawbox=x=92:y=103:w=132:h=60:color=white:t=fill:enable='{flash}',fps={fps}",
                      "-c:v","libx264","-preset","ultrafast","-c:a","aac","-shortest",str(path)]
                subprocess.run(args,check=True)
                result=av.analyze_auto(path,40)
                self.assertGreaterEqual(result.pulses,5)
                self.assertAlmostEqual(result.recording_fps,fps,delta=.3)
                self.assertAlmostEqual(result.audio_late_ms,shift*1000,delta=25)
                if fps==60:
                    transformed=Path(tmp)/"oblique-vfr.mov"
                    subprocess.run(["ffmpeg","-v","error","-y","-i",str(path),"-ss","2.7",
                        "-t","14","-vf","perspective=x0=15:y0=10:x1=308:y1=1:x2=0:y2=230:x3=317:y3=220:sense=destination,eq=brightness=-0.10:contrast=0.82,select='not(eq(mod(n,5),0))',pad=320:400:0:80:black",
                        "-fps_mode","vfr","-c:v","libx264","-preset","ultrafast","-c:a","aac",str(transformed)],check=True)
                    result=av.analyze_auto(transformed,40)
                    self.assertGreaterEqual(result.pulses,5)
                    self.assertAlmostEqual(result.audio_late_ms,shift*1000,delta=25)
