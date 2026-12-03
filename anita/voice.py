"""Explicit voice selection. No environment reads or provider connection at import."""
import asyncio
from dataclasses import dataclass, replace
import logging
import re
import time

from livekit.agents import APIConnectOptions, APIError, APIStatusError, APITimeoutError, tts

TTS_CONNECTION = APIConnectOptions(timeout=5, max_retry=1)
AUDIO_IDLE_TIMEOUT = 15.0
VOICE_KEYS = frozenset({'ANITA_VOICE_PROVIDER', 'ELEVEN_API_KEY', 'ELEVENLABS_VOICE_ID',
    'ELEVENLABS_VOICE_ID_ALTERNATIVA', 'ELEVENLABS_MODEL'})
APPLICATION_KEYS = VOICE_KEYS | {'OPENAI_API_KEY', 'TWENTY_BASE_URL', 'TWENTY_API_KEY'}


@dataclass(frozen=True)
class VoiceSelection:
    provider: str
    voice: str
    tts_model: str = ''

    @property
    def metadata(self):
        return dict(voice_provider=self.provider, voice=self.voice, tts_model=self.tts_model)


def select_voice(settings):
    provider = settings.voice_provider
    if provider not in ('openai', 'elevenlabs'):
        raise ValueError('voice_provider_invalid')
    if provider == 'openai':
        return VoiceSelection(provider, settings.openai_voice)
    if not settings.eleven_api_key.strip():
        raise ValueError('eleven_api_key_missing')
    if not re.fullmatch(r'[A-Za-z0-9]{20,64}', settings.eleven_voice_id):
        raise ValueError('eleven_voice_id_invalid')
    if settings.eleven_voice_id_alternative and not re.fullmatch(r'[A-Za-z0-9]{20,64}', settings.eleven_voice_id_alternative):
        raise ValueError('eleven_alternative_voice_id_invalid')
    if settings.eleven_model != 'eleven_flash_v2_5':
        raise ValueError('eleven_model_unsupported')
    return VoiceSelection(provider, settings.eleven_voice_id, settings.eleven_model)


def safe_error(error):
    if isinstance(error, APIStatusError):
        code = error.status_code
        return APIStatusError('eleven_http_error', status_code=code,
            retryable=bool(error.retryable) if code == -1 else code == 429 or code >= 500)
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return APITimeoutError('eleven_audio_timeout')
    return APIError('eleven_synthesis_failed', retryable=bool(getattr(error, 'retryable', False)))


class _ProviderLogFilter(logging.Filter):
    """Provider diagnostics can contain response bodies; retain only fixed codes."""
    def filter(self, record):
        allowed=set(logging.makeLogRecord({}).__dict__)
        for key in set(record.__dict__)-allowed:record.__dict__.pop(key,None)
        record.msg = 'eleven_provider_diagnostic'
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        return True


class GuardedTTS(tts.TTS):
    """Public adapter over the official plugin, with a single bounded retry budget.

    Each active stream owns its plugin connection, so retiring a stalled socket
    cannot disrupt another concurrent synthesis. Only public provider methods are
    used. Provider retries are disabled; the adapter can replay text only before
    any audio has escaped to LiveKit.
    """
    def __init__(self, factory, *, idle_timeout=AUDIO_IDLE_TIMEOUT):
        prototype = factory()
        super().__init__(capabilities=prototype.capabilities, sample_rate=prototype.sample_rate,
            num_channels=prototype.num_channels)
        self.factory = factory
        self.prototype = prototype
        self.idle_timeout = idle_timeout
        self.streams = set()

    @property
    def model(self): return self.prototype.model

    @property
    def provider(self): return 'elevenlabs'

    def stream(self, *, conn_options=TTS_CONNECTION):
        result = GuardedStream(self, conn_options)
        self.streams.add(result)
        return result

    def synthesize(self, text, *, conn_options=TTS_CONNECTION):
        # The framework's chunked wrapper retries partial output; forbid that
        # extra budget. LiveKit's selected streaming path uses the budget above.
        return self._synthesize_with_stream(text, conn_options=replace(conn_options, max_retry=0))

    async def aclose(self):
        await asyncio.gather(*(stream.aclose() for stream in list(self.streams)))
        await self.prototype.aclose()


class GuardedStream:
    def __init__(self, owner, conn_options):
        self.owner = owner
        self.conn_options = conn_options
        self.events = []
        self.retries = 0
        self.partial = False
        self.deadline = None
        self.armed = asyncio.Event()
        self.closed = False
        self.transition = False
        self.span = None
        from anita.observability.runtime import resolve_observation
        observation = resolve_observation()
        if observation:
            self.span = observation.runtime.tracer.start_span('anita.tts', attributes={
                'anita.tts.provider':'elevenlabs', 'anita.tts.model':owner.model})
        self._open()

    def _open(self):
        self.provider = self.owner.factory()
        self.provider.on('metrics_collected', lambda event: self.owner.emit('metrics_collected', event))
        self.inner = self.provider.stream(conn_options=replace(self.conn_options, max_retry=0))
        for method, value in self.events:
            getattr(self.inner, method)(value) if method == 'push_text' else getattr(self.inner, method)()
        self.transition = False

    def push_text(self, text):
        self.events.append(('push_text', text))
        if not self.transition:self.inner.push_text(text)
        if text.strip() and self.deadline is None:
            self.deadline = time.monotonic() + self.owner.idle_timeout
            self.armed.set()

    def flush(self):
        self.events.append(('flush', None))
        if not self.transition:self.inner.flush()

    def end_input(self):
        self.events.append(('end_input', None))
        if not self.transition:self.inner.end_input()

    def __aiter__(self): return self
    @property
    def done(self): return self.inner.done
    @property
    def exception(self): return self.inner.exception

    async def _next(self):
        next_audio = asyncio.create_task(self.inner.__anext__())
        armed = asyncio.create_task(self.armed.wait())
        try:
            while True:
                timeout = max(0, self.deadline-time.monotonic()) if self.deadline is not None else None
                done, _ = await asyncio.wait({next_audio, armed} if not armed.done() else {next_audio},
                    timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                if next_audio in done: return next_audio.result()
                if not done: raise APITimeoutError('eleven_audio_timeout')
        finally:
            for task in (next_audio, armed):
                if not task.done(): task.cancel()
            await asyncio.gather(next_audio, armed, return_exceptions=True)

    async def __anext__(self):
        while True:
            try:
                result = await self._next()
                self.partial = True
                self.deadline = time.monotonic() + self.owner.idle_timeout
                return result
            except (StopAsyncIteration, asyncio.CancelledError): raise
            except Exception as original:
                error = safe_error(original)
                retry = (error.retryable and not self.partial and self.retries < self.conn_options.max_retry)
                if self.span:
                    code = ('http_'+str(error.status_code) if error.status_code in (401,403,429) else 'http_other') if isinstance(error, APIStatusError) else ('timeout' if isinstance(error, APITimeoutError) else 'synthesis_failed')
                    self.span.set_attribute('anita.tts.error', code)
                self.owner.emit('error', tts.TTSError(timestamp=time.time(), label='elevenlabs',
                    error=error, recoverable=retry))
                self.transition = True
                await self.inner.aclose()
                await self.provider.aclose()
                if not retry: raise error from None
                self.retries += 1
                await asyncio.sleep(.1 if self.retries == 1 else self.conn_options.retry_interval)
                self.deadline = time.monotonic() + self.owner.idle_timeout if self.deadline else None
                self._open()

    async def aclose(self):
        if not self.closed:
            self.closed = True
            try:
                await self.inner.aclose()
                await self.provider.aclose()
            finally:
                self.owner.streams.discard(self)
                if self.span: self.span.end(); self.span = None

    async def __aenter__(self): return self
    async def __aexit__(self, *args): await self.aclose()


def create_tts(settings, *, http_session=None):
    selection = select_voice(settings)
    if selection.provider == 'openai': return None
    from livekit.plugins import elevenlabs
    provider_logger = logging.getLogger('livekit.plugins.elevenlabs')
    if not any(isinstance(item, _ProviderLogFilter) for item in provider_logger.filters):
        provider_logger.addFilter(_ProviderLogFilter())
    return GuardedTTS(lambda: elevenlabs.TTS(api_key=settings.eleven_api_key,
        voice_id=selection.voice, model=selection.tts_model, language='es',
        sync_alignment=True, http_session=http_session))


def close_on_tts_error(session):
    """Close once on first definitive public TTS error; no CRM/model retries."""
    closing = False
    def on_error(event):
        nonlocal closing
        if getattr(event.error, 'type', None) == 'tts_error' and not event.error.recoverable and not closing:
            closing = True
            session.shutdown(drain=False)
    session.on('error', on_error)
