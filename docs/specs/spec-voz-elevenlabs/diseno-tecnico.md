# Diseño técnico

## Ensamblaje

Una factoría pequeña de voz bajo `anita/voice.py` concentra selección, validación
y metadata efectiva; `anita/assistant.py` sigue ensamblando la sesión. No crear
un catálogo genérico de proveedores ni mover reglas de negocio.

```text
Entrada audio → OpenAI Realtime → texto / llamadas CRM
                                   ↓ texto de respuesta
                              ElevenLabs TTS → IO LiveKit → usuario
                                                   ↓
                                            grabación existente
```

Ruta actual: `RealtimeModel` con audio y sin TTS externo. Ruta nueva:
`RealtimeModel(modalities=["text"])` y `AgentSession(tts=elevenlabs.TTS(...))`.
Mantener `input_audio_transcription`, `tool_choice="auto"`, ocho tools y
`max_tool_steps=8`. Importar ElevenLabs solo donde corresponde y conservar
importación de módulos sin carga de credenciales ni conexión a proveedores.

## Configuración

| Variable | Regla |
|---|---|
| `ANITA_VOICE_PROVIDER` | `openai` default; `elevenlabs` opt-in; rechazar desconocido |
| `ELEVEN_API_KEY` | secreto, `repr=False`, requerido solo en modo ElevenLabs |
| `ELEVENLABS_VOICE_ID` | ID activo explícito; validar estructura/límite, nunca nombre/URL |
| `ELEVENLABS_VOICE_ID_ALTERNATIVA` | ID opcional para comparación; no fallback |
| `ELEVENLABS_MODEL` | `eleven_flash_v2_5` inicial; soporte explícito y validado en esta entrega |
| `OPENAI_REALTIME_MODEL` | conservar `gpt-realtime-2.1` |
| `OPENAI_REALTIME_VOICE` | conservar `marin` para ruta OpenAI |

Flash2.5 es un candidato compatible documentado para streaming y español; no
afirmar que es la mejor voz disponible. Antes de fijar activación, comprobar
modelo/voice access con la cuenta del usuario y muestras breves. Si no es
compatible, registrar el resultado y adaptar la propuesta con evidencia,
sin cambiar silenciosamente de modelo ni comprar un plan.

El ajuste inicial usa voz/idioma explícitos y configuración estable de síntesis,
sin introducir tags de emoción/SSML en el prompt de negocio. Usar los valores
del SDK/voz salvo una necesidad demostrada; documentar lo que queda fijado.
La sincronización de transcripción debe probarse usando la salida realmente
reproducida. No reconstruir playout a partir de toda la respuesta del modelo.

## Reutilización y riesgos comprobados

- `config.py`: dotenv local al iniciar; Settings sin carga al importar. Añadir
  campos y validación condicional, sin volver obligatoria Eleven para OpenAI.
- `assistant.py:create_session/prepare_history`: factoría y metadata efectiva;
  el campo `voice` actual siempre dice OpenAI y debe corregirse en el modo nuevo.
- SDK1.8.13 `voice/agent_activity.py`: ruta Realtime de texto llama TTS y conserva
  `provider_request_ids`; habilita truncación por texto en interrupciones. Esto
  es evidencia de compatibilidad, no prueba de funcionamiento con la cuenta.
- `history/capture.py` y `observability/projection.py`: conservar APIs públicas,
  asociación `response_id`, ventanas observadas e inferencias nativas. Comprobar
  métricas tardías y respuestas con tools; no resolver huecos inventando spans.
- `observability/runtime.py` e `integrations/langfuse.py`: allowlists actuales
  son deliberadamente restrictivas y no describen TTS. Ampliación exacta para
  metadata de voz/spans técnicos TTS; mantener filtro final en todos los canales.
  Duración/proveedor no implican nuevos tokens LLM ni precio estimado fiable.
  Metadata propuesta en historial: `voice_provider`, `voice`, `tts_model`;
  en traza: `langfuse.trace.metadata.voice_provider/voice/tts_model`. Proveedor
  enum, modelo TTS permitido y voz alfanumérica acotada. Exportar como metadata
  técnica validada; no pasar un voice ID Eleven por el redactor de IDs UUID
  ni ampliar genéricamente los IDs de diálogo. Prueba OTLP conserva metadata
  efectiva y sigue eliminando claves/errores nativos crudos.
- `recordings/capture.py` y grabación de salas: operan en IO/track finales.
  Reutilizarlas con sample rate Eleven real y cancelación, sin segunda tubería.
- `scripts/telefonia_vps.py:apply`: `application.env` solo admite OpenAI/Twenty.
  Ampliar nombres concretos para proveedor/Eleven. Systemd ya lee ese archivo;
  mantener0600 y persistencia. El instalador no debe reiniciar llamadas.

## Privacidad y errores

La voz necesita el texto original que Anita debe pronunciar. La redacción para
observabilidad se aplica a su copia exportada, no al audio dirigido al usuario.
El audio original sigue siendo privado y puede contener datos personales.

No serializar `Settings`, excepciones/headers completos ni config TTS con clave.
Incluir la clave nueva en saneamiento/escaneo de secretos donde sea necesario.
El redactor/exportador no se flexibiliza por prefijos o atributos arbitrarios.
Usar el endpoint oficial del plugin; no añadir un base URL configurable.

Validación local falla antes de la sesión si faltan campos. El acceso real y
restricciones de plan se comprueban en un preflight explícito de verificación.
Durante llamada, los límites de conexión/reintentos de TTS deben quedar finitos
y documentados; un error definitivo cierra el job sin cancelar el publicador
ni el servidor. Registrar error/captura parcial y permitir siguiente llamada.
No sintetizar con otra voz después de un resultado incierto ni repetir tools.

En SDK1.8.13 no basta con esperar el cierre automático: el umbral genérico
`max_unrecoverable_errors` permite varios errores. Configurar para la ruta
Eleven una política por evento público de error TTS: al primer no recuperable,
cancelar/cerrar la sesión una sola vez y drenar historial. Los recuperables usan
solo el presupuesto finito documentado del SDK. Probar primer401 definitivo,
fallo antes de audio, desconexión parcial y ausencia de tareas huérfanas.
Fijar `tts_conn_options` a conexión5s y `max_retry=1`. Conservar la regla SDK
de no reintentar tras emitir audio parcial. Añadir límite de15s sin nuevos
frames una vez enviado el primer texto al sintetizador, mediante una extensión
pública acotada si el plugin no cubre esa espera; cancelación inmediata al
colgar/interrumpir. No confundir el timeout de conexión con un timeout de
inactividad de un WebSocket ya conectado.
El límite se arma solo para síntesis activa y se desarma al terminar o
interrumpir; el silencio entre turnos de conversación no dispara este cierre.

Mantener dimensiones independientes: fallo de respuesta/historial, integridad
de captura y estado de entrega. El archivo del IO realmente reproducido puede
estar íntegro y entregarse `verified` aunque TTS haya fallado o el usuario
haya interrumpido la respuesta. No marcar esa grabación perdida por inferencia.

## Entrega y reversión

Primero spike con plugin real, luego implementación y pruebas del principal.
Muestras/E2E sintéticos sin micrófono, bocinas ni escrituras Twenty reales.
Se autoriza consumo breve de las APIs configuradas para comprobar esta función;
no prueba de carga ni grandes lotes de síntesis.

Para activar VPS, usar el coordinador/gate existente, preservar estado anterior
en archivo privado y esperar quiescencia; instalar lock sin cambio general de
versiones, transferir solo nombres necesarios y recargar agente en idle. Comprobar
readiness, admisión y que publicador/almacenes/telefonía siguen operativos.
Si falla, restaurar proveedor/config anterior y verificarlo antes de abrir gate.
Una segunda llamada sintética debe funcionar sin reinicio. La prueba humana
posterior confirma acento, naturalidad, fluidez y grabación telefónica percibida.

`scripts/voz_vps.py` concentra la operación selectiva. Reutilizar
`anita.rooms.maintenance.maintenance` y comprobaciones de idle/control existentes
en `scripts.langfuse_publico`; snapshot/configuración se leen dentro del bloqueo.
No reutilizar `telefonia_vps.drain_restart`: está orientado a certificado/SIP y
reinicia otro servicio. Readiness incluye agente nuevo estable/registrado además
de control/proxy/publicador; systemd activo por sí solo no demuestra registro.
