"""Foreground group signals and explicit failed-encoder recovery, synthetic only."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from anita.recordings.encoder import inspect_wav,wav_header
from anita.recordings.recovery import recover_pcm,remove_local_audio
from anita.recordings.store import Store
from anita.recordings.purge import purge
from anita.recordings.signals import start_child


class ForegroundSignalTests(unittest.TestCase):
    def test_spawn_failure_restores_the_parent_signal_mask(self):
        from unittest.mock import Mock
        previous=signal.pthread_sigmask(signal.SIG_BLOCK,set())
        def fail():
            self.assertIn(signal.SIGINT,signal.pthread_sigmask(signal.SIG_BLOCK,set()))
            raise OSError('synthetic_spawn_failure')
        with self.assertRaises(OSError): start_child(Mock(start=fail))
        self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK,set()),previous)

    def test_foreground_group_ctrl_c_and_pending_bootstrap_signal(self):
        for mode in ('capture','bootstrap'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as root:
                process=subprocess.Popen([sys.executable,'-m','scripts.probar_grabaciones_senales',mode,str(Path(root).resolve()/'spool')],
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
                try:
                    self.assertTrue(select.select([process.stdout],[],[],15)[0],'fixture startup deadline')
                    ready=json.loads(process.stdout.readline())
                    self.assertTrue(ready['ready'])
                    os.killpg(process.pid,signal.SIGINT)
                    output,error=process.communicate(timeout=15)
                    self.assertEqual(process.returncode,0,error)
                    result=json.loads(output.strip())
                    self.assertTrue(result['survived']);self.assertTrue(result['reaped'])
                    if mode=='capture':
                        self.assertEqual(result['capture'],'finalized');self.assertEqual(result['cause'],'none')
                        self.assertTrue(result['exact'])
                    else: self.assertEqual(result['exit'],0)
                    with self.assertRaises(ProcessLookupError): os.kill(ready['child'],0)
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid,signal.SIGKILL)
                        process.communicate(timeout=5)
                    process.stdout.close();process.stderr.close()


class IdentityRepository:
    def __init__(self,manifest):
        self.row={'metadata':{'recording':manifest.identity,'observability':{'trace_id':manifest.trace_id}},'lifecycle':'closed'}
    async def get(self,cid): raise AssertionError('must not read conversation content')
    async def get_recording_identity(self,cid): return self.row


class FailedEncoderRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();os.chmod(self.temp.name,0o700)
        self.store=Store(Path(self.temp.name).resolve()/'spool')
        self.manifest=self.store.create(str(uuid4()),uuid4().hex,uuid4().hex[:16],source='synthetic')
        self.manifest.capture='failed';self.manifest.cause='encoder_failed';self.manifest.delivery='pending'
        self.store.save(self.manifest)
        self.path=self.store.path(self.manifest.recording_id,'audio.wav')
        fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as file:
            wav_header(file,0)
            file.write(struct.pack('<hh',4000,-6000)*1600+b'\x01')
        self.original=self.path.read_bytes()
        self.repository=IdentityRepository(self.manifest)
    def tearDown(self): self.temp.cleanup()
    async def recover(self):
        return await recover_pcm(self.store,self.manifest.recording_id,self.repository,min_free=0)
    async def test_recovery_keeps_original_cause_and_partial_after_retry(self):
        result=await self.recover()
        self.assertEqual((result.capture,result.cause,result.delivery),('partial','encoder_failed','pending'))
        self.assertEqual(result.size,6444);self.assertAlmostEqual(result.duration,.1)
        self.assertEqual(result.sha256,hashlib.sha256(self.path.read_bytes()).hexdigest())
        backup=self.store.path(result.recording_id,'audio-original.wav')
        self.assertEqual(backup.read_bytes(),self.original);self.assertEqual(backup.stat().st_mode&0o777,0o600)
        self.assertEqual(self.path.read_bytes()[44:],self.original[44:-1])
        inspect_wav(self.path)
        # A crash between file replace and manifest save is safely retryable.
        self.store.save(self.manifest)
        retried=await self.recover()
        self.assertEqual(retried.sha256,result.sha256);self.assertEqual(backup.read_bytes(),self.original)
    async def test_foreign_format_is_rejected_without_changes_or_backup(self):
        with self.path.open('r+b') as file: file.seek(20);file.write(struct.pack('<H',3))
        original=self.path.read_bytes()
        with self.assertRaises(ValueError): await self.recover()
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse(self.store.path(self.manifest.recording_id,'audio-original.wav').exists())
        with self.assertRaises(ValueError): inspect_wav(self.path,repair=True)
        self.assertEqual(self.path.read_bytes(),original)
    async def test_tombstone_identity_active_encoder_and_delivery_block_repair(self):
        for condition in ('identity','active','encoder','media','finalized','tombstone'):
            with self.subTest(condition=condition):
                self.repository=IdentityRepository(self.manifest)
                candidate=self.store.load(self.manifest.recording_id)
                if condition=='identity': self.repository.row['metadata']['recording']={}
                if condition=='active': self.repository.row['lifecycle']='active'
                if condition=='encoder': candidate.encoder_pid=os.getpid()
                if condition=='media': candidate.media_id='existing'
                if condition=='finalized': candidate.capture='finalized'
                if condition=='tombstone': self.store.tombstone(candidate.recording_id)
                self.store.save(candidate)
                with self.assertRaises(Exception): await self.recover()
                self.assertEqual(self.path.read_bytes(),self.original)
                self.store.save(self.manifest)
    async def test_backup_mismatch_fails_closed_and_preserves_both(self):
        await self.recover()
        with self.path.open('r+b') as file: file.seek(44);file.write(b'xxxx')
        changed=self.path.read_bytes()
        with self.assertRaises(ValueError): await self.recover()
        self.assertEqual(self.path.read_bytes(),changed)
        self.assertEqual(self.store.path(self.manifest.recording_id,'audio-original.wav').read_bytes(),self.original)
    async def test_capacity_limit_aborts_before_creating_a_backup(self):
        with self.assertRaises(ValueError):
            await recover_pcm(self.store,self.manifest.recording_id,self.repository,max_spool=1,min_free=0)
        self.assertEqual(self.path.read_bytes(),self.original)
        self.assertFalse(self.store.path(self.manifest.recording_id,'audio-original.wav').exists())
    async def test_purge_and_local_purge_remove_backup_and_partial_temporaries(self):
        await self.recover()
        rid=self.manifest.recording_id
        for name in ('audio-original.tmp','audio-recovery.tmp'):
            self.store.path(rid,name).write_bytes(b'fixture')
        result=await purge(self.store,rid,None)
        self.assertTrue(result.local_purged)
        for name in ('audio.wav','audio-original.wav','audio-original.tmp','audio-recovery.tmp'):
            self.assertFalse(self.store.path(rid,name).exists())
        remove_local_audio(self.store,rid)  # Idempotent local command path.


if __name__=='__main__': unittest.main()
