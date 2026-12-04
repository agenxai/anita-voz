"""Terminable filesystem operations; no executor threads can outlive deadlines."""
import asyncio
import multiprocessing
import time

from .signals import start_child,child_signal_policy


def _run(connection,operation,root,manifest,repair):
    child_signal_policy()
    try:
        from .store import Store
        store=Store(root)
        if operation=='save':
            store.save(manifest);result={}
        elif operation=='inspect':
            from .encoder import inspect_wav
            result=inspect_wav(store.path(manifest.recording_id,'audio.wav'),repair=repair)
        elif operation=='recover_pcm':
            from .recovery import recover_file
            result=recover_file(store,manifest)
        else: raise ValueError('invalid_operation')
        connection.send(('ok',result))
    except BaseException:
        connection.send(('error',{}))
    finally: connection.close()


async def file_task(operation,root,manifest,*,repair=False,timeout=5):
    context=multiprocessing.get_context('spawn')
    read,write=context.Pipe(duplex=False)
    process=None
    try:
        try:
            process=context.Process(target=_run,args=(write,operation,str(root),manifest,repair),daemon=False)
            start_child(process)
        except Exception:
            raise ValueError('file_operation_start_failed') from None
        write.close()
        deadline=time.monotonic()+timeout
        while not read.poll():
            if time.monotonic()>=deadline: raise TimeoutError('file_operation_timeout')
            if not process.is_alive(): raise ValueError('file_operation_failed')
            await asyncio.sleep(.01)
        status,result=read.recv()
        while process.is_alive() and time.monotonic()<deadline: await asyncio.sleep(.01)
        if process.is_alive(): raise TimeoutError('file_operation_timeout')
        if status!='ok': raise ValueError('file_operation_failed')
        return result
    finally:
        try:
            if process is not None:
                try:
                    if process.pid is not None:
                        if process.is_alive(): process.kill()
                        process.join(timeout=1)
                finally:
                    process.close()
        finally:
            read.close();write.close()
