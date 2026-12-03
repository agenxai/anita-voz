# Fuentes contrastadas

Consulta del 3 de diciembre de2026. Las capacidades documentadas no equivalen
a validación con las voces/cuenta del usuario.

- [MCP LiveKit: OpenAI Realtime con TTS separado](https://docs.livekit.io/agents/models/realtime/openai/#plugin-separate-tts).
  Confirma audio de entrada, modalidad de respuesta texto y TTS externo en sesión.
- [MCP LiveKit: plugin ElevenLabs Python](https://docs.livekit.io/agents/models/tts/elevenlabs/).
  Autenticación propia, selección de voz/modelo, streaming y transcripción alineada.
  Usar plugin directo; la disponibilidad en LiveKit Inference es otra modalidad.
- [ElevenLabs: modelos](https://elevenlabs.io/docs/overview/models).
  Flash2.5 como candidato de síntesis de baja latencia; comprobar disponibilidad.
- [ElevenLabs: streaming](https://elevenlabs.io/docs/eleven-api/guides/how-to/text-to-speech/streaming).
  Generación incremental y selección explícita `eleven_flash_v2_5`.
- [ElevenLabs: idioma y acento](https://elevenlabs.io/docs/help-center/product/core-capabilities/text-to-speech/how-do-i-select-the-language-and-accent).
  El acento depende de la voz seleccionada y muestras de origen.
- [ElevenLabs: consulta de una voz](https://elevenlabs.io/docs/api-reference/voices/get).
  Metadatos/acceso y restricciones de la voz mediante API autenticada.

## Contraste local

Base `da664ca5a879be852c4fe7faae747f998909028b`. Revisión principal y subagente
de solo lectura, sin producto, APIs de pago, audio ni infraestructura modificados.
SDK local LiveKit Agents1.8.13: `voice/agent_activity.py` implementa Realtime de
texto con TTS, conserva `provider_request_ids` y utiliza IO final para playout.
`assistant.py`, `history/capture.py`, `observability/{runtime,projection}.py`,
`integrations/langfuse.py` y `scripts/telefonia_vps.py` sustentan el mapa del plan.
El plugin ElevenLabs todavía no forma parte de las dependencias de esta base.
