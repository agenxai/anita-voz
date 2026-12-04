"""Addon drift and cross-process barriers, without DNS/VPS mutation."""
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch,AsyncMock
from anita.rooms.maintenance import admission,maintenance
from scripts import langfuse_publico as public
from scripts import telefonia_vps as vps


def cut(gate,started,finished):
    with maintenance(gate,timeout=5):
        started.set();finished.wait(5)


def paused_join(gate,entered,release):
    os.environ['ANITA_SIP_DRAIN_FILE']=str(gate)
    with admission():
        entered.set();release.wait(5)


class Maintenance(unittest.TestCase):
    def test_inflight_before_db_row_blocks_cut_and_other_maintenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate=Path(tmp)/'drain';entered=mp.Event();release=mp.Event();started=mp.Event();finish=mp.Event()
            join=mp.Process(target=paused_join,args=(gate,entered,release));join.start()
            self.assertTrue(entered.wait(3))
            operation=mp.Process(target=cut,args=(gate,started,finish));operation.start()
            try:
                deadline=time.monotonic()+3
                while not gate.exists() and time.monotonic()<deadline:time.sleep(.01)
                self.assertTrue(gate.exists());self.assertFalse(started.is_set())
                with self.assertRaisesRegex(ValueError,'maintenance_busy'):
                    with maintenance(gate):pass
                with patch.dict(os.environ,ANITA_SIP_DRAIN_FILE=str(gate)):
                    with self.assertRaisesRegex(ValueError,'sip_draining'):
                        with admission():pass
                release.set();self.assertTrue(started.wait(3));self.assertTrue(gate.exists())
            finally:
                release.set();finish.set();join.join(6);operation.join(6)
                for process in (join,operation):
                    if process.is_alive():process.terminate();process.join()
            self.assertEqual(join.exitcode,0);self.assertEqual(operation.exitcode,0);self.assertFalse(gate.exists())

    def test_foreign_gate_and_failed_operation_never_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate=Path(tmp)/'drain';gate.write_text('foreign')
            with self.assertRaisesRegex(ValueError,'foreign_gate'):
                with maintenance(gate):pass
            self.assertEqual(gate.read_text(),'foreign');gate.unlink()
            with self.assertRaises(RuntimeError):
                with maintenance(gate):raise RuntimeError('failed')
            self.assertTrue(gate.exists())


class Addon(unittest.TestCase):
    def test_render_overlay_preservation_and_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()/'pilot';vps.render(directory);base=(directory/'compose.yaml').read_bytes()
            public.render(directory);self.assertFalse(public.render(directory));self.assertEqual(public.overlay(directory),[])
            public.set_enabled(directory,True);vps.validate(directory)
            self.assertEqual(public.overlay(directory),['-f',directory/'langfuse-publico/compose.yaml'])
            self.assertFalse(vps.render(directory));self.assertEqual((directory/'compose.yaml').read_bytes(),base)
            (directory/'langfuse-publico/compose.yaml').unlink()
            with self.assertRaises((ValueError,FileNotFoundError)):vps.validate(directory)

    def test_runtime_exact_optin_and_private_restoration(self):
        from anita.rooms.config import RoomSettings
        from dotenv import dotenv_values
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()/'pilot';vps.render(directory);public.runtime(directory,True)
            env=dotenv_values(directory/'runtime.env')
            with patch.dict(os.environ,env,clear=True):self.assertEqual(RoomSettings.load().media_origin,public.MEDIA)
            env['ANITA_ROOMS_PUBLIC_MEDIA_ENABLED']='false'
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaisesRegex(ValueError,'media_origin_invalid'):RoomSettings.load()
            env['ANITA_ROOMS_PUBLIC_MEDIA_ENABLED']='true';env['ANITA_ROOMS_MEDIA_ORIGIN']=public.MEDIA+'.evil'
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaisesRegex(ValueError,'media_origin_invalid'):RoomSettings.load()
            public.runtime(directory,False)
            with patch.dict(os.environ,dotenv_values(directory/'runtime.env'),clear=True):self.assertEqual(RoomSettings.load().media_origin,'http://localhost:19090')


class DNS(unittest.IsolatedAsyncioTestCase):
    async def test_second_host_collision_causes_zero_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()/'pilot';vps.render(directory);public.render(directory)
            client=AsyncMock();client.values={'CLOUDFLARE_ZONE_ID':'z'}
            client.request.side_effect=[[],[{'comment':'foreign'}]]
            with self.assertRaisesRegex(ValueError,'collision'):await public.dns(client,directory)
            self.assertEqual([c.args[1] for c in client.request.await_args_list],['GET','GET'])


class WebAdmission(unittest.IsolatedAsyncioTestCase):
    async def test_real_post_gate_denies_without_effects_and_normal_post_holds_lease(self):
        import fcntl
        from types import SimpleNamespace
        from uuid import uuid4
        from aiohttp.test_utils import TestClient,TestServer
        from anita.rooms.api import application
        with tempfile.TemporaryDirectory() as tmp:
            gate=Path(tmp)/'drain';cid=str(uuid4());control=AsyncMock();service=AsyncMock()
            row={'call_id':cid,'state':'preparing','room_intent':True}
            async def leased(*args):
                fd=os.open(gate.with_name(gate.name+'.admissions'),os.O_RDWR)
                try:
                    with self.assertRaises(BlockingIOError):fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                finally:os.close(fd)
                return row
            control.create.side_effect=leased;control.get.return_value=row;service.reconcile.side_effect=leased
            settings=SimpleNamespace(key='key',secret='secret',control_secret='x'*32)
            client=TestClient(TestServer(application(control,AsyncMock(),service,settings)))
            await client.start_server()
            try:
                headers={'X-Anita-Control':'x'*32,'X-Anita-Owner':'o'*32,'Idempotency-Key':str(uuid4())}
                with patch.dict(os.environ,ANITA_SIP_DRAIN_FILE=str(gate)):
                    gate.touch()
                    response=await client.post('/calls',headers=headers)
                    self.assertEqual(response.status,503);control.create.assert_not_awaited();service.reconcile.assert_not_awaited()
                    gate.unlink()
                    response=await client.post('/calls',headers=headers)
                    self.assertEqual(response.status,200);self.assertEqual((await response.json())['call_id'],cid)
                    control.create.assert_awaited_once();service.reconcile.assert_awaited_once()
                    with maintenance(gate,timeout=0):pass
            finally:await client.close()


class Readiness(unittest.TestCase):
    def test_private_readiness_waits_and_checks_active_after_probes(self):
        with patch.object(public,'private_probe',side_effect=[OSError(),None]) as probe,patch.object(vps,'command') as command,patch.object(public.time,'sleep') as sleep:
            public.private_ready(Path('/unused'))
        self.assertEqual(probe.call_count,2);sleep.assert_called_once_with(.25)
        self.assertEqual(command.call_count,3)

    def test_private_readiness_timeout_preserves_failure(self):
        with patch.object(public,'private_probe',side_effect=RuntimeError('not_ready')),patch.object(vps,'command'):
            with self.assertRaisesRegex(RuntimeError,'readiness_failed'):public.private_ready(Path('/unused'),timeout=0)

    def test_private_probe_existing_routes_and_authenticated_control(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        import threading
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path,dict(self.headers)))
                self.send_response(404 if self.path.startswith('/calls/') else 401);self.end_headers()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);vps.write_env(root/'runtime.env',{'ANITA_ROOMS_CONTROL_PORT':str(server.server_port),'ANITA_SIP_PROXY_PORT':str(server.server_port),'ANITA_ROOMS_CONTROL_SECRET':'sentinel-private'})
                public.private_probe(root)
            self.assertEqual(requests[0][0],'/calls/00000000-0000-0000-0000-000000000000')
            self.assertEqual(requests[0][1]['X-Anita-Control'],'sentinel-private')
            self.assertEqual(requests[1][0],'/rtc/validate');self.assertNotIn('X-Anita-Control',requests[1][1])
        finally:server.shutdown();server.server_close();thread.join(3)

    def test_apply_refreshes_recovery_state_after_acquiring_coordinator(self):
        from contextlib import contextmanager
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()/'pilot';vps.render(directory);public.render(directory)
            @contextmanager
            def changed_state(*args):
                public.set_enabled(directory,True)
                yield
            with patch('anita.rooms.maintenance.maintenance',changed_state),patch.object(vps,'require_host'),patch.object(vps,'verify_resources'),patch.object(vps,'verify_units'),patch.object(public,'wait_idle'),patch.object(vps,'command'),patch.object(vps,'compose',side_effect=RuntimeError('gateway_failed')),patch.object(public,'runtime') as runtime,patch.object(public,'reload'),patch.object(public,'ready'):
                with self.assertRaisesRegex(RuntimeError,'gateway_failed'):public.apply(directory)
            self.assertTrue(public.validate(directory)['enabled'])
            runtime.assert_called_once_with(directory,True)

if __name__=='__main__':unittest.main()
