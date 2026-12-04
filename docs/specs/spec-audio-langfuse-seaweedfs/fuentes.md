# Fuentes y contraste · 1 de diciembre de 2026

Se consultó el **MCP de documentación LiveKit** con `docs_search` y `get_pages`
y documentación oficial Langfuse/SeaweedFS. Las páginas actuales no garantizan
que toda opción exista en las versiones instaladas: SP-1 debe comprobarlo.

| Fuente primaria | Qué respalda y límite |
| --- | --- |
| [LiveKit: modos de arranque](https://docs.livekit.io/agents/server/startup-modes/) | Consola sin transporte LiveKit y grabación local mediante `--record`. No implica grabación Egress ni telefonía. |
| [LiveKit: SessionReport](https://docs.livekit.io/reference/python/livekit/agents/voice/report/) | Ruta y timestamp inicial del audio como campos públicos del reporte. |
| [LiveKit: grabación](https://docs.livekit.io/testing/observability/recording/) | Egress para medios de salas hacia almacenamiento propio; distinto de Agent Insights Cloud. |
| [LiveKit: Agent Insights](https://docs.livekit.io/testing/observability/insights/) | Diferencia de pipelines y límites de la captura por entrada/salida del agente. No ofrecer ese dashboard Cloud como parte del montaje autoalojado. |
| [LiveKit: salidas Egress](https://docs.livekit.io/transport/media/ingress-egress/egress/outputs/) | Configuración S3 compatible, endpoint y path style para la siguiente etapa con salas. No es un módulo que grabe la consola. |
| [LiveKit: Egress autoalojado](https://docs.livekit.io/transport/self-hosting/egress/) | Servicio adicional de grabación, con dependencias de infraestructura; fuera de esta primera entrega. |
| [Langfuse: medios multimodales](https://langfuse.com/docs/observability/features/multi-modality) | Audio, API de subida y token/reproductor en self-hosting. El resolvedor de medios privados por URI `s3://` es una función Enterprise distinta; no usarla para esta solución OSS. |
| [Langfuse: blob storage](https://langfuse.com/self-hosting/deployment/infrastructure/blobstorage) | SeaweedFS soportado, credenciales locales, eventos/medios, endpoints y path style. Validar opciones contra servidor 4.90.0 antes de usarlas. |
| [SeaweedFS: licencia](https://github.com/seaweedfs/seaweedfs/blob/master/LICENSE) | Edición comunitaria Apache 2.0. No asumir condiciones de ediciones comerciales por compartir nombre. |
| [SeaweedFS: configuración S3](https://github.com/seaweedfs/seaweedfs/blob/master/weed/command/s3.go) | Endpoint y autenticación propios. Usar protocolo S3 no exige cuenta Amazon. |

## Evidencia local leída, sin credenciales

- Base Git `935fb54296511644a07c2c81fa911b8e9c3f4fdf`, PR #4 abierto hacia
  `develop`, cuya punta sigue siendo `aa8ceb9`. La rama nueva depende del PR.
- `compose.langfuse.yaml`, `scripts/langfuse_local.py` y
  `docs/langfuse-local.md`: MinIO actual almacena eventos/medios y no publica
  puerto S3. No se puede reemplazar borrando su volumen ni dejar un endpoint
  Docker inaccesible al navegador.
- `anita/assistant.py`: sesión con `record=False`, reporte al cerrar e identidad
  propia antes del saludo. `anita/history/models.py` bloquea claves audio/frames.
- `anita/observability/{runtime,projection}.py` e
  `anita/integrations/langfuse.py`: proyección redactada, allowlist final y cierre
  del contexto. El envío de un medio después de colgar necesita una ruta explícita;
  no basta añadir bytes a la metadata existente.
- SDK LiveKit instalado 1.8.13, `voice/agent_session.py`, `voice/report.py`,
  `voice/recorder_io/recorder_io.py` y `job.py`: consola graba aun con
  `record=False`, archivo `audio.ogg`, canales 0/1 y reporte público. El grabador
  nativo usa una cola sin máximo; sus límites requieren ensayo/decisión explícita.
- SDK Langfuse instalado 5.2.0, `api/media/client.py`: operaciones públicas
  get-upload-url/get/patch con trace/observation IDs y hash/longitud/MIME. Esto
  prueba disponibilidad del cliente, no compatibilidad final con la UI 4.90.0.

Las versiones del agente y Langfuse se conservan como punto de partida. El
release/digest SeaweedFS se fijará durante SP-1; todavía no se descargaron
imágenes, instalaron dependencias, migraron objetos ni capturó audio en esta fase.

## Contraste durante implementación

- [SeaweedFS4.56 release](https://github.com/seaweedfs/seaweedfs/releases/tag/4.56):
  release30nov2026; manifiestoDocker fijado sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d, ARM64/AMD64 comprobados.
- [Langfuse configuración](https://langfuse.com/self-hosting/configuration):
  contraste con fuente env.mjs/getMediaStorageClient/mediaService/media-deletion
  tagv4.90.0: INTERNAL_ENDPOINT soportado; GET/PATCHmedios públicos, sinDELETE.
- MCP LiveKit docs_search sobre IO/recording y SDKinstalado1.8.13 contrastados con
  clases públicas AudioInput/AudioOutput y playback events. Cola RecorderIO no
  acotada descarta uso nativo para este contrato; WAV aceptado y reproducido en OSS.
- API v2observations es ruta de lectura inmediata; APIlegacytraces puede retrasarse.
  Token @@@langfuseMedia:type=audio/wav|id=...|source=file@@@ comprobado con GET/hash
  y reproducción navegador, sin resolvedorEnterprise ni almacenamientoAmazon.
