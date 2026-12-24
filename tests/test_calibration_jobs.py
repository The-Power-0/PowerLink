"""Deferred executor ownership and cleanup without a Home Assistant install."""
import ast
import asyncio
import importlib
import logging
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "powerlink"
pkg = types.ModuleType("powerlink_calibration_job_tests")
pkg.__path__ = [str(ROOT)]
sys.modules.setdefault(pkg.__name__, pkg)
av = importlib.import_module(pkg.__name__ + ".av_calibration")
registry_module = importlib.import_module(pkg.__name__ + ".calibration_registry")


def worker(analyze):
    # Execute the real worker with injected HA-free dependencies.
    tree = ast.parse((ROOT / "calibration_http.py").read_text())
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
                and n.name == "_finish_analysis")
    namespace = {"asyncio": asyncio, "shutil": shutil, "_analyze": analyze,
                 "CalibrationError": av.CalibrationError,
                 "_LOGGER": logging.getLogger(__name__)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "calibration_http.py", "exec"), namespace)
    return namespace["_finish_analysis"]


class Hass:
    async def async_add_executor_job(self, fn, *args):
        return await asyncio.to_thread(fn, *args)


class JobLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_owns_lock_until_cleanup_and_returns_result(self):
        registry = registry_module.CalibrationRegistry()
        job = registry.begin_job("admin")
        await registry.lock.acquire()
        directory = tempfile.mkdtemp()
        path = Path(directory) / "capture.mov"
        path.write_bytes(b"existing capture")
        measurement = av.measure([2,6,10],[2.1,6.1,10.1],60,0)

        async def analyze(*args):
            self.assertTrue(registry.lock.locked())
            self.assertTrue(path.exists())
            self.assertEqual(registry.job_status(job,"admin")["status"],"processing")
            return measurement

        await worker(analyze)(Hass(),registry,job,directory,path,"living","pcm","paired",None,0,0)
        self.assertFalse(registry.lock.locked())
        self.assertFalse(path.exists())
        status = registry.job_status(job,"admin")
        self.assertEqual(status["status"],"complete")
        self.assertEqual(status["result"]["recommended_delay_ms"],-100)
        self.assertIn(status["result"]["result_id"],registry.results)

    async def test_decode_failure_still_releases_and_deletes(self):
        registry = registry_module.CalibrationRegistry()
        job = registry.begin_job("admin")
        await registry.lock.acquire()
        directory = tempfile.mkdtemp()
        path = Path(directory) / "capture.mov"
        path.write_bytes(b"existing capture")
        async def analyze(*args):
            raise av.CalibrationError("Video decoding timed out")
        await worker(analyze)(Hass(),registry,job,directory,path,"living","pcm","paired",None,0,0)
        self.assertFalse(registry.lock.locked())
        self.assertFalse(Path(directory).exists())
        self.assertEqual(registry.job_status(job,"admin"),
                         {"status":"error","error":"Video decoding timed out"})

    async def test_canceled_worker_cleans_up_and_unlocks(self):
        registry = registry_module.CalibrationRegistry()
        job = registry.begin_job("admin")
        await registry.lock.acquire()
        directory = tempfile.mkdtemp()
        path = Path(directory) / "capture.mov"
        path.write_bytes(b"existing capture")
        entered = asyncio.Event()
        async def analyze(*args):
            entered.set()
            await asyncio.Future()
        task = asyncio.create_task(worker(analyze)(Hass(),registry,job,directory,path,"living","pcm","paired",None,0,0))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(registry.lock.locked())
        self.assertFalse(Path(directory).exists())
        self.assertEqual(registry.job_status(job,"admin")["status"],"error")

    async def test_post_returns_202_while_background_job_owns_upload(self):
        registry = registry_module.CalibrationRegistry()
        entered, release = asyncio.Event(), asyncio.Event()
        paths=[]
        measurement=av.measure([2,6,10],[2.1,6.1,10.1],60,0)
        async def analyze(hass,path,*args):
            paths.append(path)
            self.assertEqual(path.read_bytes(),b"x"*2048)
            entered.set()
            await release.wait()
            return measurement

        class TestHass(Hass):
            tasks=[]
            def async_create_task(self,coro):
                task=asyncio.create_task(coro)
                self.tasks.append(task)
                return task

        hass=TestHass()
        controller=types.SimpleNamespace(calibration=registry,devices={"living":True},
            app_pairings=types.SimpleNamespace(token_digests={"living":"paired"}))
        class Content:
            async def iter_chunked(self,size):
                yield b"x"*2048

        class Request:
            query={"device":"living","mode":"pcm","current":"0","deferred":"1"}
            app={"hass":hass}
            content_length=2048
            content=Content()
            def __getitem__(self,key):
                self.assert_key(key)
                return types.SimpleNamespace(id="admin")
            def assert_key(self,key):
                if key!="user": raise KeyError(key)

        def json_response(body,**kwargs):
            return body,kwargs.get("status",200)

        tree=ast.parse((ROOT/"calibration_http.py").read_text())
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="CalibrationView")
        post=next(n for n in cls.body if isinstance(n,ast.AsyncFunctionDef) and n.name=="post")
        namespace={"asyncio":asyncio,"Path":Path,"tempfile":tempfile,"shutil":shutil,
            "_admin":lambda _:controller,"_analyze":analyze,"_finish_analysis":worker(analyze),
            "MODES":av.MODES,"MAX_UPLOAD":av.MAX_UPLOAD,"Ruler":av.Ruler,
            "CalibrationError":av.CalibrationError,"KEY_HASS_USER":"user","HEADERS":{},
            "web":types.SimpleNamespace(json_response=json_response)}
        exec(compile(ast.Module(body=[post],type_ignores=[]),"calibration_http.py","exec"),namespace)
        response,status=await namespace["post"](None,Request())
        self.assertEqual(status,202)
        job=response["job_id"]
        await entered.wait()
        self.assertTrue(registry.lock.locked())
        self.assertTrue(paths[0].exists())
        self.assertEqual(registry.job_status(job,"admin")["status"],"processing")
        release.set()
        await asyncio.gather(*hass.tasks)
        self.assertFalse(registry.lock.locked())
        self.assertFalse(paths[0].exists())
        self.assertEqual(registry.job_status(job,"admin")["status"],"complete")
