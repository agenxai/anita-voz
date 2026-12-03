# Voz ElevenLabs

La ruta compatible sigue siendo `ANITA_VOICE_PROVIDER=openai`, voz `marin`,
OpenAI Realtime `gpt-realtime-2.1` y ASR `gpt-4o-transcribe/es`. Una clave Eleven
presente no activa el proveedor. Para optar por ElevenLabs se configura:

```dotenv
ANITA_VOICE_PROVIDER=elevenlabs
ELEVEN_API_KEY=…
ELEVENLABS_VOICE_ID=…
ELEVENLABS_VOICE_ID_ALTERNATIVA=…
ELEVENLABS_MODEL=eleven_flash_v2_5
```

No versionar estos valores. `.env.local` y los archivos operativos son privados
0600. La voz principal es explícita; la alternativa solo se usa para comparación.
Para cambiar la voz de sesiones futuras se sustituye el ID principal. No existe
fallback ni selección aleatoria. Solo Flash2.5 está habilitado en esta entrega.
El plugin oficial se fija en1.8.13, sin actualizar LiveKit Agents ni OpenAI.

Realtime conserva audio de entrada, modelo, prompt, saludo y ocho herramientas;
en esta ruta produce texto que el plugin sintetiza con idioma `es` y alineación
activada. El encoding inicial es el default oficial `mp3_22050_32`, que el plugin
convierte en PCM22050Hz mono. Se conservan ajustes de la voz del proveedor.
La grabación sigue capturando el IO/track final, incluyendo interrupciones;
no se guarda otra copia de audio generada a partir del texto completo.

## Fallos y observabilidad

La conexión tiene límite5s y el adaptador tiene un solo reintento total previo
al primer frame. Los reintentos del plugin interno están desactivados para no
multiplicar presupuestos. Cada stream posee su conexión y cierra recursos al
terminar, cancelar o reintentar. El watchdog comienza con el primer texto y limita
la inactividad de audio a15s; el silencio entre turnos no lo activa. Tras audio
parcial no hay retry.401/403/404 son definitivos;429 y errores temporales usan el
presupuesto finito. El primer error definitivo TTS cierra la sesión por evento
público sin esperar el umbral genérico del SDK ni repetir herramientas CRM.

Los errores exportados usan códigos acotados. Se filtran mensajes, excepciones y
extras de logs del plugin, y el historial conserva solo el tipo técnico del error.
La traza y el historial incluyen `voice_provider`, `voice` y `tts_model` efectivos.
Los spans `anita.tts` contienen duración, proveedor/modelo y código de error;
no son generaciones ni añaden tokens. El ID de voz se valida como metadata técnica
separada del redactor de diálogo. Las allowlists finales permanecen exactas.
Fallo de respuesta, captura y entrega son estados independientes: una grabación
íntegra del audio reproducido puede entregarse `verified` aun si la síntesis falló.

## Comprobación local sin dispositivos

El consumo breve de APIs está autorizado para estas pruebas. Comparar cada voz
con el plugin streaming real, sin abrir micrófono ni bocinas:

```sh
uv run python -m scripts.probar_voz sample --resultado verificaciones/voz-principal.wav
uv run python -m scripts.probar_voz sample --alternativa --resultado verificaciones/voz-alternativa.wav
```

Cada destino debe ser nuevo; WAV y JSON quedan0600. El reporte omite IDs/clave,
contiene primer audio observado, duración y formato, y no acredita escucha humana.
Para audio de entrada real (WAV sintético PCM16 mono24kHz), Realtime, TTS real,
historial PostgreSQL y alta/actualización en CRM simulado:

```sh
uv run python -m scripts.probar_voz e2e --solicitud /ruta/ficticia.wav --telefono /ruta/contacto.wav --journal verificaciones/voz-journal --resultado verificaciones/voz-e2e.json
```

Requiere `HISTORY_TEST_DATABASE_URL` exclusivo de pruebas. Este harness no envía
registros a Twenty, no abre hardware, no publica ni repara medios manualmente.
La validación independiente del principal debe acreditar Langfuse API/UI,
publicación automática de salas, cancelación y segunda sesión; no inferir esas
aceptaciones de una muestra aislada.

## VPS: cambio selectivo y reversión

Solo después de revisión y pruebas, el principal instala código/lock revisados
en `/opt/anita-voz` con dependencias frozen. El proceso de instalación de paquetes
usa máscara022 para dejar código/directorios legibles al usuario `anita-voz`;
configuración, snapshots y credenciales conservan0600. Verificar el import del
plugin **como usuario del servicio**, además del proceso registrado/healthy.
Una instalación root con máscara077 puede dejar el paquete como namespace vacío
para ese usuario aunque los probes root funcionen. No sincronizar `.env.local` completo.
Crear un env0600 que contenga únicamente nombres `ANITA_VOICE_PROVIDER` y/o
`ELEVEN_API_KEY`, `ELEVENLABS_VOICE_ID`, `ELEVENLABS_VOICE_ID_ALTERNATIVA`,
`ELEVENLABS_MODEL` necesarios para el cambio. El helper conserva OpenAI/Twenty
existentes y el instalador de telefonía acepta/preserva esta allowlist al reaplicar.

```sh
/opt/anita-voz/.venv/bin/python -m scripts.voz_vps apply --voice-env /etc/anita-voz/voice-selection.env
/opt/anita-voz/.venv/bin/python -m scripts.voz_vps rollback --snapshot /etc/anita-voz/voice/before-ID.env
```

El helper exige host/directorio/unidades propios; toma mantenimiento exclusivo,
cierra admisión nueva y espera llamadas, salas, sockets y entregas en idle.
Lee configuración y crea snapshot0600 **dentro del bloqueo**. Solo cambia
`application.env` atómicamente y reinicia `anita-agent.service`. Antes de retirar
el gate exige proceso estable5s, registro de worker en la invocación nueva,
health8081 y control/proxy/publicador. No reinicia SIP, Server, Egress, almacenes,
Traefik ni publicador. No cambia Twilio/DNS/firewall.

La reversión restaura solo las claves de voz del snapshot y conserva otros
secretos vigentes. Un cambio fallido con restauración/readiness verificados
retira su gate y reporta `voice_change_rolled_back`. Una restauración incierta
conserva el gate para recuperación explícita. Errores de validación previos a
mutación no mantienen cerrada la admisión. No retirar gates ajenos.

OpenAI es una reversión administrativa para sesiones posteriores, nunca una voz
alternativa silenciosa durante una llamada. Acento, naturalidad y fluidez requieren
la escucha posterior del usuario; no se prometen menor latencia ni capacidad.
