---
title: Salas web y publicación automática del audio de Anita
type: feature
ticket: ''
created: 2026-12-01
status: built
baseline_revision: c2093d2986fcddf5fe73cc5cb5dc7b7f30e87c98
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context:
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/epic-livekit-salas-web.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/diseno-tecnico.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/validacion.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** hoy la prueba usa consola y publicar audio requiere otro comando.
**Approach:** interfaz oficial adaptada, Server/Redis/Egress autoalojados y un publicador continuo fuera del job. Éxito: colgar desde la web libera micrófono, cierra solo la llamada y deja ambas voces en su traza original sin intervención; otra llamada funciona sin reiniciar servidores.

El usuario aprobó el alcance y autorizó implementación con Sol y revisión/feedback del principal el 2026-12-01. El campo pending de la spec versionada describe su estado anterior; esta autorización posterior habilita el desarrollo, incluido el spike local. La llamada humana se solicita después de validar.

## Boundaries & Constraints

**Always:** cumplir R1–R10, C1–C8 y V-01–V-20 de los contratos. Conservar Realtime, prompt/voz/ASR, ocho tools/reglas CRM, historial/journal/CLI, redacción, Messages/IO y grabaciones v1. Mantener datos, claves y volúmenes existentes. IDs opacos, control durable y manifiestos estrictos; micrófono ≤2 s, cierre ≤30 s, ausencia45 s, límite primero30 min/100 MiB y entrega≤120 s para fixture90 s sano, según A3.

**Never:** SIP/PSTN/número, memoria entre llamadas, nuevo CRM/modelo/STT/TTS, despliegue público o HA; Twenty real o audio humano en pruebas automáticas. No Ctrl+C para colgar, publicación manual como aceptación, reejecutar CRM/modelo al recuperar audio, recrear trazas borradas, registrar webhook/EgressInfo crudos, borrar/rotar recursos previos ni fusionar PR4/PR6.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| Inicio | operador autenticado pulsa Hablar | sala/dispatch propios, claim previo a Realtime/historial, tracks y Egress antes del saludo | fallo visible y limpieza; no charla sin grabación aparente |
| Colgar | doble clic, backend lento, respuesta/tool activa | tracks paran inmediatamente, cierre idempotente solo de su sala | reconciliar cierre perdido; resultado CRM incierto conservado |
| Reconexión/aislamiento | corte breve, pestaña cerrada, dos salas | CID estable durante reconexión; nuevas llamadas con IDs nuevos | ausencia acotada; sin cruces ni duplicados |
| Finalización | Egress terminal + archivo esperado | original OGG y derivado WAV16k estéreo0usuario/1Anita verificados | parcial/ausente/incierto explícitos; no aceptar solo COMPLETE |
| Recuperación | timeout de efecto externo, proceso/PG/S3/Langfuse caído | adoptar efecto propio comprobable y retomar tareas sin modelo/CRM | estado durable, leases/fencing y reintentos acotados |
| Acceso/purga | ID/JWT ajeno, webhook falso, cancelación concurrente | rechazo y tombstone previo a retirar objetos propios | sin resurrección, lectura arbitraria o daño a medios compartidos |

</frozen-after-approval>

## Code Map

Rutas siguientes relativas al workspace padre; prefijo del producto `sesion2-agentes-voz/agente-python/`.

- `agent.py:main`, `anita/assistant.py:entrypoint/prepare_history/on_session_end`: AgentServer permanente, sesión, UUID y raíz existentes; añadir rama sala sin alterar consola.
- `anita/history/capture.py`, `anita/services/history.py`, `anita/observability/{runtime,projection}.py`: reutilizar captura pública, redacción, correlación y cierre por conversación.
- `anita/integrations/history_postgres.py`: PG existente; repositorio nuevo de control separado de sus proyecciones.
- `anita/recordings/{store,processor,purge,recovery}.py`: atomicidad/locks/tombstones/CLI v1, pipeline de medios. Distinguir root pendiente antes del uploader que hoy marca missing_trace.
- `anita/integrations/{langfuse_media,s3_archive}.py`: API OSS, registro/upload/hash/asociación y copia S3 verificada.
- `scripts/probar_{historial_audio,langfuse_audio,grabaciones_spike}.py`, `tests/`: reutilizar fixtures, CRM simulado y patrones de evidencia.

## Tasks & Acceptance

**Execution:** las rutas de cada tarea llevan el prefijo del producto indicado arriba.

- [x] `compose.livekit.yaml`, `livekit-infra/` privado, `scripts/livekit_local.py`, `scripts/probar_salas_spike.py` — fijar imágenes/digests, red Mac/ICE, Egress estéreo y backup seguro; demostrar barrera sin habla y saludo completo antes de ampliar.
- [x] `web/` — adoptar starter SHA oficial/licencia/lock, autenticación local, API calls/token/end/events con autorización/CSRF y backend propietario de IDs; transcripciones nativas, parada inmediata y estados de audio. Sin fallback Cloud/debug/fuentes remotas.
- [x] `anita/rooms/` — configuración, migración aditiva, control/claims/intenciones durables, adaptador LiveKit, allowlist de eventos y reconciliación; persistir antes de efectos y adoptar incertidumbre sin retries ciegos.
- [x] `anita/assistant.py`, `agent.py` — claim antes de sesión, enlazar CID/root/recording, RoomIO, readiness, cierre por participante/supervisor con timeout; preservar flujo consola.
- [x] `anita/recordings/`, `scripts/grabaciones.py`, `anita/rooms/worker.py` — manifiesto v2, original/derivado, normalización acotada, backup Egress y servicio continuo con root/history gate, leases y publicación verificada; ampliar cancelación/purga sin romper v1.
- [x] `tests/`, `web/` pruebas, `scripts/probar_salas*.py` — cubrir matriz y todos V-01–V-20 con fixtures propios; fallos, privacidad, reinicios, llamadas consecutivas y aislamiento sin Twenty real.
- [x] `docs/salas-web.md`, `README.md`, `.env.example`, `verificaciones/README.md` — arranque/paro, credenciales privadas, pendientes, cuotas, recuperación, purga y rollback; evidencia saneada y límites honestos.

- [x] Prueba humana del flujo normal: el 2 de diciembre el usuario confirmó otra llamada completa desde la web, colgado y contenido disponible en Langfuse. El principal verificó closed/finalized/verified y entrega en un intento sin publicación manual. Evidencia y límites en `docs/salas-web-validacion.md`.
- [ ] Completar aceptación de escucha: confirmación explícita de ambos lados de la grabación en Langfuse. No se infiere de los estados técnicos ni del reporte de disponibilidad del contenido.

**Acceptance Criteria:**
- Given servicios locales sanos, when fixture ficticio≤90 s conversa por navegador y cuelga, then tracks paran≤2 s, sesión≤30 s y audio verified≤120 s en misma traza con diálogo/IO/tools, saludo y roles comprobados.
- Given una sala B activa y A cerrada, when inicia una segunda llamada y se reinician servicios nuevos, then B sigue y las tareas retoman sin cruces, pérdida de pendientes o acciones comerciales repetidas.
- Given fallos y entradas hostiles de la matriz, when recupera destino o purga, then estados son veraces, secretos ausentes y no resucitan medios ni trazas.
- Given base previa, when corre regresión y consulta archivos/trazas v1, then features y datos se conservan. El principal acredita evidencia antes de solicitar aceptación humana.

## Implementation Notes

Verificación del implementador antes de revisión:213/213 sin skips25.649s. Tras los tres parches de revisión, el principal ejecutó218/218 sin skips27.165s; frontend7/7, install frozen, build/lint, lock y compileall correctos. La segunda inspección independiente confirmó resueltos los tres hallazgos.

Implementado en el laboratorio local con manifiesto v2 estricto y consola/v1
conservados. Versiones/digests y procedencia están en Compose/PROVENANCE; puertos
3004/3005 por colisión previa con HyperFrames. Seaweed volumen.max16 conserva
volumen/keys y78objetos verificados. Decodificador arm64 fijado en contenedor sin
red, memoria512MiB, PIDs32, readonly/capdrop; cleanup de huérfanos tras SIGKILL.
Admisión reserva500MiB por llamada dentro de cuota compartida2GiB antes de efectos.
Cierre/purge comparten lock; identidad/terminal Egress durables incluso cancelado.
Publicación independiente de supervisión, custody antes de gates,5intentos de
procesamiento con backoff y lease/fencing. Recuperación scoped del journal exige
lock y prueba host/PID muerto; no infiere muerte por vencimiento de lease.

Casos reales: transporte/canales/S3, comercial PROCESS con4tools, browser normal,
dos llamadas con /end abortado, dos salas simultáneas con marcadores exclusivos,
backup tras recrear Egress, jobSIGKILL y reinicio backend/testPG/Langfuse. Principal
contrastó normal/comercial/backup/API/UI/hashes y conservación. Matriz detallada
[docs/salas-web-validacion.md](../../salas-web-validacion.md) distingue efectos
reales, fakes, reloj acelerado y casos pendientes. Validación adicional real: señales Egress22/22 con silencio, solapamiento, corte
y republicación; purga v2 durante captura de primario y backup nativos, temporales
canarios y protectores v1 con asociaciones compartidas reales intactos. La matriz
registra reconexión real12.061s, recuperación1.004s e IDs/Egress/PIDs estables;
UI reconoce Reconnecting y SignalReconnecting sin recrear sesión/token. Sala
asignada ausente cierra con room_missing y sigue terminal Egress (PG/transport).
Las tareas técnicas están comprobadas; aceptación humana posterior permanece
aparte y no se marca aceptada por estos ensayos. No hubo micrófono humano ni Twenty real.


Última verificación del principal después de los parches: spike real correcto y llamada Realtime sintética nueva de52.4605s,4turnos/3tools, historial closed/synced, audio verified14.075s sin comando de publicación ni reparación. API/hash/PCM/parentSPAN verificados; todos los procesos de fixture terminados. Evidencia privada `salas-principal-post-review.json`.

## Plan Change Log

## Review Triage Log

| Hallazgo | Veredicto | Ruta | Evidencia del principal |
| --- | --- | --- | --- |
| Quick-1 · job sin claim cierra llamada ajena | medium | patch | `room_entrypoint` asigna cid antes de claim; al devolver None, el except invoca `Control.end(cid)` sin verificar propiedad del claim. End no comprueba job/claim. Corrección local aplicada y verificada: claim rechazado no cierra ni finaliza; test con claim real PostgreSQL, duplicado y sala incorrecta ejecutado en suite218. |
| Quick-2 · cierre previo a StartEgress conserva pendiente/reserva | high | patch | La rama closing de servicio no resuelve una grabación vinculada sin start_intent; Publisher retorna por terminal_status nulo y Control.reserve sigue sumando delivery waiting_capture. Corregido y ejecutado en suite218: ausencia comprobada de intento resuelve ambos almacenes missing/failed y libera reserva; arranque incierto permanece separado, sin inferir terminal. |
| Quick-3 · copia vieja del manifiesto después de publicar | high | patch | Processor carga y guarda otro objeto bajo lock. Si falla get/recording SQL después de devolver, el catch de Publisher guarda su objeto anterior y pierde media_id/verified/intentos. Purge considera media_id vacío como sin adjunto y podría afirmar borrado sin retirarlo. Corregido mediante recarga durable bajo lock; tests ejecutados con Processor real y efectos SQL/medios simulados para fallo de lectura y commit con ack perdido conservan media_id/verified/intentos y no republican al reiniciar. |

## Design Notes

Una feature transversal con tareas dependientes, no varias entregas independientes. Nuevo paquete de salas evita sobrecargar assistant; reutilizar procesador/uploader tipados en lugar de duplicar publicación. Control en esquema PG propio; call_id no reemplaza CID. Egress LEFT usuario/RIGHT Anita produce OGG, conserva original y transforma a WAV; backup persistente accesible desde host necesita recuperación propia, no replay nativo. Digests/red/readiness son hechos del spike, no supuestos de éxito.

## Verification

- `uv run python -m unittest discover -s tests -v` con `HISTORY_TEST_DATABASE_URL` aislada: suite completa sin skips, con regresión previa.
- `uv lock --check` y `uv run python -m compileall -q anita scripts`: dependencias y sintaxis válidas.
- `pnpm --dir web install --frozen-lockfile`, `pnpm --dir web build` y comandos de lint/tests declarados en `web/package.json`: instalación reproducible y UI/API verificadas.
- `uv run python -m scripts.probar_salas_spike` y guion E2E añadido por implementación: audio sintético/red/readiness/canales y flujo automático, sin micrófono humano.
- Principal: inspección API Langfuse/DB, hash/PCM/saludo, UI y monitoreo de llamadas/fallos V-01–V-20; repetir con fixtures independientes. Datos completos solo privados ignorados; pendientes humanos explícitos.
