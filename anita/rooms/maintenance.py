"""Cross-process admission barrier and exclusive, owned maintenance gate.

Shared leases span joins/streams, including awaits before a DB row exists.
Never unlink lock files: inode identity is part of the protocol.
"""
import asyncio
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import time


def gate_path():
    value=os.getenv('ANITA_SIP_DRAIN_FILE')
    return Path(value) if value else None


def open_lock(path):
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    if os.geteuid()==0:
        owner=Path(path).parent.stat();os.fchown(fd,owner.st_uid,owner.st_gid)
    return fd


@contextmanager
def admission():
    gate=gate_path()
    if gate is None:
        yield;return
    fd=open_lock(gate.with_name(gate.name+'.admissions'))
    try:
        try:fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('sip_draining') from None
        if gate.exists():raise ValueError('sip_draining')
        yield
    finally:os.close(fd)


@contextmanager
def maintenance(gate,timeout=2100):
    """Only the creator removes a gate, and only on successful completion.

    The operation lock is acquired before creating the gate. Existing shared
    admission leases finish naturally; no new leases pass the gate meanwhile.
    On any failure retain the gate for explicit operator recovery.
    """
    gate=Path(gate);operation=open_lock(gate.with_name(gate.name+'.maintenance'))
    barrier=None;owned=None
    try:
        try:fcntl.flock(operation,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('maintenance_busy') from None
        try:fd=os.open(gate,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        except FileExistsError:raise ValueError('maintenance_foreign_gate') from None
        owned=os.fstat(fd);os.close(fd)
        barrier=open_lock(gate.with_name(gate.name+'.admissions'));deadline=time.monotonic()+timeout
        while True:
            try:fcntl.flock(barrier,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise TimeoutError('maintenance_admissions_pending')
                time.sleep(.05)
        yield
        current=gate.lstat()
        if (current.st_dev,current.st_ino)!=(owned.st_dev,owned.st_ino):raise ValueError('maintenance_gate_replaced')
        gate.unlink()
    finally:
        if barrier is not None:os.close(barrier)
        os.close(operation)
