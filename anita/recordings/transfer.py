"""Bounded streaming PUT in a killable process (including slow filesystem reads)."""
import asyncio
import base64
import multiprocessing
import os
import time

from .signals import start_child,child_signal_policy
import aiohttp


async def _put(url,path,size,mime,sha256,timeout):
    async def chunks():
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as file:
            while data:=file.read(65536): yield data
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout,connect=3,sock_read=10),trust_env=False) as client:
        async with client.put(url,data=chunks(),headers={
            'Content-Type':mime,'Content-Length':str(size),
            'x-amz-checksum-sha256':base64.b64encode(bytes.fromhex(sha256)).decode()},allow_redirects=False) as response:
            await response.content.read(65536)
            return response.status in (200,201,204)


def _run(connection,args):
    child_signal_policy()
    try: connection.send(asyncio.run(_put(*args)))
    except BaseException: connection.send(False)
    finally: connection.close()


async def put_file(url,path,manifest,timeout):
    context=multiprocessing.get_context('spawn')
    read,write=context.Pipe(duplex=False)
    process=None
    try:
        try:
            process=context.Process(target=_run,args=(write,(url,str(path),manifest.size,manifest.mime,manifest.sha256,timeout)),daemon=False)
            start_child(process)
        except Exception:
            raise ValueError('upload_start_failed') from None
        write.close();deadline=time.monotonic()+timeout
        while not read.poll():
            if time.monotonic()>=deadline: raise TimeoutError('upload_timeout')
            if not process.is_alive(): return False
            await asyncio.sleep(.01)
        result=read.recv()
        while process.is_alive() and time.monotonic()<deadline: await asyncio.sleep(.01)
        if process.is_alive(): raise TimeoutError('upload_timeout')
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
