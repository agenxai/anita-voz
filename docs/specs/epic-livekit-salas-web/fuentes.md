# Fuentes y evidencia contrastadas

Consulta: 1 de diciembre de 2026. Soporta [el contrato](epic-livekit-salas-web.md)
y [el diseño](diseno-tecnico.md). Se consultó el MCP de documentación de LiveKit;
las versiones/repositorios se contrastaron en lectura. No se ejecutó el spike.

| ID | Fuente primaria y aplicación |
| --- | --- |
| LK-1 | [Self-hosting](https://docs.livekit.io/transport/self-hosting/), [local](https://docs.livekit.io/transport/self-hosting/local/), [puertos](https://docs.livekit.io/transport/self-hosting/ports-firewall/): Server autoalojado, transporte y diferencias de red. |
| LK-2 | [Transcripciones](https://docs.livekit.io/agents/multimodality/text/), [sesiones frontend](https://docs.livekit.io/frontends/build/sessions/), [starter React](https://docs.livekit.io/frontends/start/starter-apps/react/): RoomIO/text streams y UI. |
| LK-3 | [Job lifecycle](https://docs.livekit.io/agents/server/job/), [sesiones](https://docs.livekit.io/agents/logic/sessions/), [dispatch](https://docs.livekit.io/agents/server/agent-dispatch/): cierre por sesión y asignación del agente. |
| LK-4 | [Egress autoalojado](https://docs.livekit.io/transport/self-hosting/egress/), [API](https://docs.livekit.io/reference/other/egress/api/), [ejemplo de canales](https://docs.livekit.io/reference/other/egress/examples/#recording-an-agent-and-a-caller-on-separate-channels), [outputs](https://docs.livekit.io/transport/media/ingress-egress/egress/outputs/): MediaSource/AudioConfig, formatos, destinos y estados. |
| LK-5 | [Webhooks](https://docs.livekit.io/intro/basics/rooms-participants-tracks/webhooks-events/), [API Egress](https://docs.livekit.io/reference/other/egress/api/): firma, finalización y reconciliación. SDK público WebhookReceiver y TokenVerifier contrastados. |
| LK-6 | [Tokens y grants](https://docs.livekit.io/frontends/reference/tokens-grants/): privilegios y límites de revocación en self-host. |
| UI-1 | [Starter React fijado](https://github.com/livekit-examples/agent-starter-react/tree/a9b1d2a6e47a3c1caf179b27da40bbffc4ef83bb): código real de token route, fallback, controles, caché y transcript; licenciaMIT. |
| BASE-1 | [Spec Langfuse](../spec-langfuse-trazabilidad/SPEC.md), [historial](../spec-guardar-conversaciones/SPEC.md) y código local de captura/proyección/configuración. Contratos existentes; no describen salas ya probadas. |
| BASE-2 | [Spec audio](../spec-audio-langfuse-seaweedfs/SPEC.md), [manual](../../grabaciones-locales.md), store/processor/LangfuseMedia locales. Captura consola, formatov1, reintentos y purga; publicación actual manual. |

## Hallazgos del código que cambian el diseño

- `anita/assistant.py`: prepare_history rechaza grabación de sala con el flag actual; no basta cambiar LIVEKIT_URL. El CID nace en HistoryRecorder y debe mapearse al control web.
- `anita/recordings/store.py`: schema1 solo permite console/synthetic, WAV16k2canales. `langfuse_media.py` fija MIME y roles; se requiere extensión versionada, no un payload arbitrario.
- `anita/recordings/processor.py`: no se invoca al cerrar y asume archivo local finalizable; necesita servicio durable de salas y barrera de disponibilidad de root/historial.
- SDK Agents1.8.13: RoomOptions/text_output, `lk.transcription`, session.shutdown/aclose y on_session_end están presentes. Compatibilidad frontend requiere prueba real.
- SDK api1.2.3/protocol1.1.32: nuevas clases StartEgress/MediaSource/AudioConfig presentes. No obliga a actualizar Agents para comenzar el spike.
- [Token route oficial](https://github.com/livekit-examples/agent-starter-react/blob/a9b1d2a6e47a3c1caf179b27da40bbffc4ef83bb/app/api/token/route.ts): ejemplo de desarrollo, IDs Math.random, configuración del cliente y bloqueo production; no usar sin adaptar.
- [Página oficial](https://github.com/livekit-examples/agent-starter-react/blob/a9b1d2a6e47a3c1caf179b27da40bbffc4ef83bb/app/page.tsx): fallback Cloud si falta configuración; removerlo en el montaje propio.
- [Botón oficial](https://github.com/livekit-examples/agent-starter-react/blob/a9b1d2a6e47a3c1caf179b27da40bbffc4ef83bb/components/agents-ui/agent-disconnect-button.tsx): no espera callbackasync antes de end; adaptar cierre durable/finally de pistas.
- [Egress sdk.go1.15](https://github.com/livekit/egress/blob/v1.15.0/pkg/pipeline/source/sdk.go): espera participantes seleccionados antes de procesar media; readiness requiere spike para no perder saludo.
- [README Egress1.15](https://github.com/livekit/egress/blob/v1.15.0/README.md), [uploader](https://github.com/livekit/egress/blob/v1.15.0/pkg/pipeline/sink/uploader/uploader.go) y [storage local fijado](https://github.com/livekit/storage/blob/4c1385486c82/local.go): fallback `backup.prefix` local ante fallo del destino primario. No aporta replay aS3 ni escritura atómica/fsync; persistencia/permisos y recuperación de bytes requieren verificación del montaje.

## Candidatos de ejecución

- [Server v1.13.11](https://github.com/livekit/livekit/releases/tag/v1.13.11), commit `385aa40f9292fe1db8caad87301e4b285b7c198a`. Docs nuevasAPI requierenServer≥1.13.5. Evitar1.13.8 por regresión de arranque Egress documentada/corregida1.13.9.
- [Egress v1.15.0](https://github.com/livekit/egress/releases/tag/v1.15.0), commit `171423b0b3e7c6531de270b16f1db4f7a6bd2084`; [workflow multiarch](https://github.com/livekit/egress/blob/v1.15.0/.github/workflows/publish-egress.yaml).
- Template SHA indicado: Node24, pnpm9.15.9, Next15.5.27/React19; lock efectivo e imágenes digest todavía por fijar en implementación.

Las fuentes actuales describen APIs más nuevas que muchos ejemplos anteriores.
Se eligió una ruta verificable con clases instaladas; no se afirma que Server,
Egress, redMac o los candidatos de imágenes ya se hayan desplegado o validado.
