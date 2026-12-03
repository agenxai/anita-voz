"""Offline checks of the real-stack isolation harness; no sockets or database."""
import json
import math
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave
from scripts.probar_sip_aislamiento import analyze_markers,check_environment,FREQUENCIES
from scripts.telefonia_vps import verify_resource_labels,PROJECT


class SpectralIsolation(unittest.TestCase):
    def audio(self,path,frequencies):
        rate=16000
        with wave.open(str(path),'wb') as audio:
            audio.setnchannels(2);audio.setsampwidth(2);audio.setframerate(rate)
            for index in range(rate*2):
                left=int(sum(9000*math.sin(2*math.pi*hz*index/rate) for hz in frequencies)/max(1,len(frequencies)))
                right=int(4000*math.sin(2*math.pi*220*index/rate))
                audio.writeframesraw(struct.pack('<hh',left,right))
    def test_pure_own_markers_pass_and_wrong_route_fails(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'audio.wav';self.audio(path,[FREQUENCIES['sip_a']])
            result=analyze_markers(path,'sip_a');self.assertGreater(result['pure_marker_windows']['sip_a'],25)
            self.assertEqual(result['pure_marker_windows']['sip_b'],0)
            with self.assertRaisesRegex(ValueError,'cross_contamination'):analyze_markers(path,'sip_b')
    def test_environment_refuses_production_or_public_control_before_network(self):
        with patch.dict(os.environ,{'ANITA_ALLOW_SYNTHETIC_OPENAI':'true','HISTORY_TEST_DATABASE_URL':'test','HISTORY_DATABASE_URL':'production'},clear=True):
            with self.assertRaisesRegex(ValueError,'isolated_history'):check_environment([],'http://127.0.0.1:13005')
        with patch.dict(os.environ,{'ANITA_ALLOW_SYNTHETIC_OPENAI':'true','HISTORY_TEST_DATABASE_URL':'test','HISTORY_DATABASE_URL':'test'},clear=True):
            with self.assertRaisesRegex(ValueError,'private_control'):check_environment([],'https://example.invalid')


class DockerOwnership(unittest.TestCase):
    def test_name_or_project_label_never_suffices_without_exact_private_instance(self):
        instance='a'*32
        for value in ({},{'com.docker.compose.project':PROJECT},
            {'com.docker.compose.project':PROJECT,'io.agenx.anita.telephony.instance':'b'*32},
            {'com.docker.compose.project':'another-project','io.agenx.anita.telephony.instance':instance}):
            with self.assertRaisesRegex(ValueError,'foreign_docker_resource'):verify_resource_labels(value,instance)
        verify_resource_labels({'com.docker.compose.project':PROJECT,'io.agenx.anita.telephony.instance':instance},instance)


class ClientDiagnostics(unittest.IsolatedAsyncioTestCase):
    async def test_already_exited_client_diagnostic_is_collected_and_reusable(self):
        import time
        from unittest.mock import AsyncMock
        from scripts.probar_sip_aislamiento import finish_sip
        with tempfile.TemporaryDirectory() as root:
            process=type('Process',(),{})();process.returncode=1
            process.communicate=AsyncMock(return_value=(b'',b'fixture_invite_rejected_407'))
            client={'directory':Path(root),'process':process,'started':time.monotonic()}
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'private_diagnostic'):await finish_sip(client)
            process.communicate.assert_awaited_once()
            evidence=json.loads((Path(root)/'diagnostic.json').read_text())
            self.assertEqual(evidence['returncode'],1)
            self.assertIn('407',evidence['stderr'])
            self.assertEqual((Path(root)/'diagnostic.json').stat().st_mode&0o777,0o600)


class IPCLogDiagnostics(unittest.TestCase):
    def test_exception_signal_survives_sdk_prepare_then_second_filter(self):
        import logging
        import sys
        from anita.rooms.logging import SIPLogFilter
        from anita.rooms.sip import SIPRejected
        for error,expected in ((SIPRejected('sip_dispatch_mismatch'),'sip_dispatch_mismatch'),
            (ValueError('caller +15555550100 secret-token'),None)):
            try:raise error
            except Exception:record=logging.LogRecord('livekit.agents',40,__file__,1,'job +15555550100',(),sys.exc_info())
            with patch.dict(os.environ,{'ANITA_SIP_ENABLED':'true'}):
                SIPLogFilter().filter(record)
                # SDK IPC prepares formatted message, drops exc_info, pickles
                # extras, then parent handlers run the same filter again.
                record.msg=logging.Formatter().format(record);record.exc_info=None;record.exc_text=None
                record=logging.makeLogRecord(record.__dict__.copy())
                SIPLogFilter().filter(record)
            output=logging.Formatter().format(record)
            self.assertIn(type(error).__name__,output)
            self.assertEqual(getattr(record,'sip_reason_code',None),expected)
            if expected:self.assertIn(expected,output)
            self.assertNotIn('15555550100',output);self.assertNotIn('secret-token',output)


def spawned_logging_hook_child(connection):
    import logging
    import os
    from livekit.agents.ipc.log_queue import LogQueueHandler
    from anita.rooms.logging import setup_job_process
    from anita.rooms.sip import SIPRejected
    os.environ['ANITA_SIP_ENABLED']='true'
    # Match SDK ordering: handler exists before public setup_fnc runs.
    handler=LogQueueHandler(connection)
    logger=logging.getLogger('fixture.spawn');logger.addHandler(handler);logger.setLevel(logging.ERROR);logger.propagate=False
    setup_job_process(None)
    try:raise SIPRejected('sip_dispatch_mismatch')
    except SIPRejected:logger.exception('caller +15555550100 secret-token')
    handler._send_q.put(None);handler.thread.join(5)


class SpawnLoggingHook(unittest.TestCase):
    def test_public_setup_installs_before_real_sdk_ipc_serialization(self):
        import logging
        import multiprocessing
        import pickle
        from anita.rooms.logging import SIPLogFilter
        context=multiprocessing.get_context('spawn');parent,child=context.Pipe(duplex=True)
        process=context.Process(target=spawned_logging_hook_child,args=(child,));process.start();child.close()
        try:
            self.assertTrue(parent.poll(15),'spawned SDK logging timed out')
            record=pickle.loads(parent.recv_bytes())
            with patch.dict(os.environ,{'ANITA_SIP_ENABLED':'true'}):SIPLogFilter().filter(record)
            text=logging.Formatter().format(record)
            self.assertIn('SIPRejected',text);self.assertIn('sip_dispatch_mismatch',text)
            self.assertNotIn('15555550100',text);self.assertNotIn('secret-token',text)
            process.join(10);self.assertEqual(process.exitcode,0)
        finally:
            if process.is_alive():process.terminate();process.join(5)
            parent.close()


class SQLDiagnosticPrivacy(unittest.TestCase):
    def test_only_allowlisted_sqlstate_constraint_survive_ipc(self):
        import logging
        from types import SimpleNamespace
        from anita.rooms.logging import SIPLogFilter
        Error=type('UniqueViolation',(Exception,),{'__module__':'psycopg.errors','sqlstate':'23505'})
        for constraint,expected in (('web_calls_participant_identity_key',True),('secret_caller_15555550100',False)):
            error=Error('SQL containing caller +15555550100');error.diag=SimpleNamespace(constraint_name=constraint)
            record=logging.LogRecord('fixture',40,__file__,1,'sql failed',(),(Error,error,None))
            with patch.dict(os.environ,{'ANITA_SIP_ENABLED':'true'}):
                SIPLogFilter().filter(record);record.msg=logging.Formatter().format(record);record.exc_info=None
                SIPLogFilter().filter(record)
            output=logging.Formatter().format(record)
            self.assertIn('sqlstate=23505',output)
            self.assertEqual('constraint=web_calls_participant_identity_key' in output,expected)
            self.assertNotIn('15555550100',output)


class ExplicitFixtureCapacity(unittest.TestCase):
    def test_count_admission_is_opt_in_and_capped_at_three(self):
        from types import SimpleNamespace
        from scripts.servir_salas_prueba import fixture_capacity_options,fixture_load
        with patch.dict(os.environ,{},clear=True):self.assertEqual(fixture_capacity_options(),{})
        with patch.dict(os.environ,{'ANITA_FIXTURE_CAPACITY':'3'}):
            options=fixture_capacity_options();self.assertEqual(options['num_idle_processes'],3)
            self.assertEqual(fixture_load(SimpleNamespace(active_jobs=[1,2,3])),options['load_threshold'])
            self.assertLess(fixture_load(SimpleNamespace(active_jobs=[1,2])),options['load_threshold'])


class SecureSourceEvidence(unittest.TestCase):
    def test_dns_certificate_and_stale_baseline_never_prove_acl(self):
        import socket
        import ssl
        import time
        from unittest.mock import MagicMock
        from scripts.probar_sip_seguro import tls_probe
        config={'host':'sip.example.invalid'}
        baseline={'passed':True,'host':config['host'],'verified_at':time.time(),
            'tls':{'peer_ip':'192.0.2.1','tls_verified':True},'secure_call':{'answered':True}}
        with patch('socket.gethostbyname',side_effect=socket.gaierror()):
            with self.assertRaisesRegex(ValueError,'dns_failed'):tls_probe(config,expect_rejected=True,baseline=baseline)
        with patch('socket.gethostbyname',return_value='192.0.2.1'),patch('socket.create_connection',side_effect=ConnectionRefusedError()):
            self.assertTrue(tls_probe(config,expect_rejected=True,baseline=baseline)['source_rejected'])
            with self.assertRaisesRegex(ValueError,'fresh_positive'):tls_probe(config,expect_rejected=True,baseline=dict(baseline,verified_at=time.time()-121))
        context=MagicMock();context.wrap_socket.side_effect=ssl.SSLCertVerificationError('invalid certificate')
        with patch('socket.gethostbyname',return_value='192.0.2.1'),patch('socket.create_connection',return_value=MagicMock()),patch('ssl.create_default_context',return_value=context):
            with self.assertRaisesRegex(ValueError,'tls_verification_failed'):tls_probe(config,expect_rejected=True,baseline=baseline)
