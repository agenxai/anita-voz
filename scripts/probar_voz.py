"""Brief plugin streaming comparison or synthetic-audio E2E; no audio devices/CRM writes."""
import argparse
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import time
import wave

from livekit.agents.utils import http_context
from anita.config import load_environment, get_settings
from anita.voice import create_tts, select_voice, TTS_CONNECTION

SAMPLE = 'Hola, soy Anita. Estoy aquí para acompañarle con sus gallinas de postura.'


async def sample(args):
    settings=replace(get_settings(),voice_provider='elevenlabs')
    if args.alternativa:
        settings=replace(settings,eleven_voice_id=settings.eleven_voice_id_alternative)
    select_voice(settings)
    target=args.resultado.absolute()
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise ValueError('voice_sample_target_exists')
    fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    frames=0;duration=0;first=None;started=time.monotonic()
    async with http_context.open():
        provider=create_tts(settings)
        try:
            with os.fdopen(fd,'wb') as raw, wave.open(raw,'wb') as output:
                output.setnchannels(provider.num_channels);output.setsampwidth(2)
                output.setframerate(provider.sample_rate)
                async with provider.stream(conn_options=TTS_CONNECTION) as stream:
                    stream.push_text(SAMPLE);stream.end_input()
                    async for event in stream:
                        if first is None:first=time.monotonic()-started
                        frames+=1;duration+=event.frame.duration
                        output.writeframes(event.frame.data.cast('B'))
        finally:await provider.aclose()
    if not frames:raise ValueError('voice_sample_empty')
    result=dict(provider='elevenlabs',model=settings.eleven_model,
        selection='alternative' if args.alternativa else 'primary',frames=frames,
        audio_seconds=round(duration,3),first_audio_seconds=round(first,3),
        elapsed_seconds=round(time.monotonic()-started,3),sample_rate=provider.sample_rate,
        human_listening=False)
    report=target.with_suffix('.json')
    with report.open('x') as file:json.dump(result,file,indent=2);file.write('\n')
    report.chmod(0o600)
    print(json.dumps(result))


async def run(args):
    load_environment()
    if args.action=='sample':return await sample(args)
    os.environ['ANITA_VOICE_PROVIDER']='elevenlabs'
    from scripts.probar_historial_audio import run as audio_run
    # This harness records DB turns/tools and a silent output. It deliberately
    # does not invoke publication/repair: automatic room publication is a separate
    # principal acceptance test on the existing supervised stack.
    await audio_run(args)
    args.resultado.chmod(0o600)


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='action',required=True)
    spike=commands.add_parser('sample');spike.add_argument('--alternativa',action='store_true')
    spike.add_argument('--resultado',type=Path,required=True,help='New private WAV path')
    e2e=commands.add_parser('e2e')
    for key in ('solicitud','telefono','journal','resultado'):e2e.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    try:asyncio.run(run(args))
    except Exception:
        parser.exit(1,'voice_probe_failed\n')


if __name__=='__main__':main()
