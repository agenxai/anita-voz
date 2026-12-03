---
title: Voz colombiana de ElevenLabs para Anita con trazabilidad conservada
type: feature
ticket: ''
created: 2026-12-03
status: built
baseline_revision: da664ca5a879be852c4fe7faae747f998909028b
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context:
  - sesion2-agentes-voz/agente-python/docs/specs/spec-voz-elevenlabs/SPEC.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-voz-elevenlabs/diseno-tecnico.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-voz-elevenlabs/validacion.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** el usuario quiere una voz más natural y colombiana para Anita y
ya configuró clave/dos voces ElevenLabs.

**Approach:** seleccionar ElevenLabs TTS con OpenAI Realtime audio→texto,
conservando agente, telefonía y trazabilidad. Éxito: conversación con voz elegida,
tools/historial/IO visibles y audio publicado automáticamente al colgar.
El usuario valida después el acento mediante escucha.

## Boundaries & Constraints

**Always:** OpenAI audio como default reversible; activación Eleven explícita;
clave privada; español, modelo Realtime/prompt/tools intactos; metadata efectiva,
redacción e IDs existentes; Sol implementa, principal revisa/prueba; activar VPS
solo tras checks, gate propio e idle, con rollback comprobable.

**Never:** fallback de voz silencioso, repetir CRM por síntesis fallida, actualizar
todo LiveKit, matar worker, copiar env completo, exponer secretos/PII, cambiar
Twilio/DNS/Server/SIP/Egress/Traefik, iniciar micrófono/bocinas, load testing,
clonar voces nuevas, compras o push/PR automático.

## I/O & Edge-Case Matrix

| Escenario | Entrada/estado | Resultado | Error |
|---|---|---|---|
| Selección | proveedor, voz principal/alternativa | voz explícita por sesión; OpenAI default | config inválida falla antes de audio |
| Conversación | audio/CRM | Realtime texto→Eleven, tools e historial coherentes | no duplicar escrituras |
| Interrupción/cierre | antes/durante TTS | cancelación y grabación del IO final | captura/error explícitos |
| Proveedor |401/403/429, timeout, desconexión | límites finitos, siguiente llamada atendida | cierre de job; no fallback implícito |
| Operación | reapply/cambio/rollback | config0600 persistente y voz efectiva | respetar gate/llamadas activas |

</frozen-after-approval>

## Code Map

Rutas del producto `sesion2-agentes-voz/agente-python/`.
- `anita/config.py`, `anita/assistant.py:create_session/prepare_history`: selección y
  metadata; hoy siempre registra voz OpenAI. Factoría pequeña `anita/voice.py`.
- `pyproject.toml`, `uv.lock`: plugin compatible1.8.13 sin actualizar stack.
- `anita/history/capture.py`, `anita/observability/projection.py`: IDs públicos y proyección
  existentes reutilizables; SDK conserva request IDs en modo texto.
- `anita/observability/runtime.py`, `anita/integrations/langfuse.py`: allowlist exacta para
  metadata/spans TTS; conservar filtros, IO redactado y uso sin duplicados.
- `anita/recordings/capture.py`, `anita/rooms/session.py`: IO/track final existente.
- `scripts/telefonia_vps.py:apply`, `anita/rooms/maintenance.py`,
  `scripts/langfuse_publico.py:wait_idle/private_probe/private_ready`: allowlist
  selectiva y mantenimiento. No usar `drain_restart` (reinicia SIP).

## Tasks & Acceptance

**Execution:**
- [x] `pyproject.toml`, `uv.lock`, `anita/voice.py`: spike real del plugin con voz
  configurada; factoría condicional y metadata, sin tocar modelo/prompt/tools.
- [x] `anita/config.py`, `.env.example`, `anita/assistant.py`: validación y ensamblaje;
  defaults compatibles, selección explícita, transcripción/salida alineada.
- [x] `anita/observability/{runtime,projection}.py`, `anita/integrations/langfuse.py`:
  conservar Messages/IO y métricas; metadata efectiva y TTS técnico acotado.
- [x] `scripts/telefonia_vps.py`, `scripts/voz_vps.py`, `tests/test_voice.py`:
  env persistente, snapshot dentro del lock/readiness agente registrado;
  primer TTS definitivo cierra job por evento público. Conexión5s/reintento1,
  inactividad de audio15s tras texto; nunca retry parcial; límites/secretos/matriz.
- [x] `scripts/probar_voz.py`, `docs/voz-elevenlabs.md`, `verificaciones/README.md`:
  comparación breve/E2E sintético y operación; principal prueba/activa en idle.

**Acceptance Criteria:**
- Given configuración OpenAI anterior, when inicia sesión sin clave Eleven,
  then conserva voz/modelo/transcripción y ocho tools sin conexión Eleven.
- Given voz Eleven accesible, when conversa con audio sintético y CRM simulado,
  then hay audio real, alta/actualización y ambos lados con IO/call IDs en Langfuse.
- Given interrupción y cuelgue normal, when termina el job, then audio de ambos
  lados se publica automáticamente en la misma raíz, sin cola falsa ni subida manual.
- Given fallos de la matriz, when agota límites, then termina sin secretos/tools
  duplicadas y una nueva sesión funciona sin reiniciar servidor.
- Given activación/reapply/rollback en idle, when termina operación, then la voz
  efectiva coincide con metadata/config persistente y telefonía/datos se conservan.

## Implementation Notes

- 2026-12-03: usuario aprobó explícitamente la spec y continuar con GPT-6.1 Sol
  implementador y revisión/pruebas del principal. Mantener el bloque frozen.
  El implementador trabaja localmente; principal realiza operaciones del VPS
  solo después de revisión y pruebas, preservando los servicios preexistentes.

- 2026-12-03 implementación local: plugin ElevenLabs1.8.13 añadido sin cambiar
  versiones existentes; selección opt-in, watchdog/retry por stream, cierre al
  primer error TTS definitivo, metadata/span técnico exactos y operación selectiva
  agente con rollback/gate/readiness. Proyección nativa y grabación reutilizadas.
- Verificación implementador:302/302 regresiones sin skips con PG exclusivo y
  Docker, más17/17 pruebas voz tras feedback gate y endurecimiento de diagnóstico;
  lock/frozen/compile/diff correctos. Spike plugin real:3.683s PCM22050mono.
  E2E sintético Realtime→texto→Eleven real+CRM simulado:10/10 checks, dos entradas,
  alta/actualización tardía y21.0s de salida en sumidero silencioso. Evidencias
  privadas ignoradas0600, sin hardware, Twenty, publicación manual o cambios VPS.
- Verificación principal:305/305 sin skips, lock/frozen en entorno nuevo,
  compile/diff y escaneo de secretos correctos. Dos salas independientes con
  CRM simulado: seis turnos/cuatro tools, IO/metadata/tokens, ambos canales/hash
  y publicación automática verified. Interrupción antes/durante voz y continuación
  probadas. Quick corrigió HTTP−1 y añadió regresión; ningún hallazgo pendiente.
- VPS: instalación/gate/idle, apply/reapply/rollback/reactivación reales; Eleven
  principal activo y otros servicios/secretos conservados. Se corrigió error
  operacional de permisos del paquete nuevo y se comprobó import como servicio;
  instrumentación transitoria retirada con SHA original. Saludo por sala del VPS,
  transcripción, cero tools, cierre y publicación automática/hash verificados sin
  reiniciar worker. Entrada silenciosa implica captura parcial esperada, no
  conversación bidireccional remota ni aceptación PSTN/acento. V12 humana pendiente.
- Servicios exclusivos de pruebas detenidos y volúmenes conservados; desarrollo
  preexistente preservado. Resultados detallados en validación y evidencias
  privadas ignoradas0600. No push/PR automático.

## Plan Change Log

## Review Triage Log

| Hallazgo | Veredicto | Evidencia y ruta |
|---|---|---|
| Quick: `safe_error`, estado HTTP−1 pierde retry | medium | Plugin1.8.13 `SynthesizeStream._run` envuelve APITimeoutError del waiter en APIStatusError sin status; el cierre de conexión usa también−1. `safe_error` lo hacía definitivo pese a retry disponible. Ruta patch: conservar recuperabilidad sin cuerpo/causa, mismo presupuesto y veto tras audio parcial; Sol corrigió `status_code=-1` conservando retryability y añadió seis escenarios de timeout/conexión envueltos, recuperación/agotamiento/audio parcial y saneamiento. Regresión principal final305/305 sin skips; lock/compile/diff correctos. |

## Design Notes

Plugin directo con cuenta propia; `modalities=["text"]`, Eleven streaming y
español. Candidato inicial Flash2.5; comprobar cuenta/voces antes de activar.
Sin plataforma nueva ni STT separado. Reutilizar IO/grabación y asociaciones;
ampliar solo allowlists concretas. No convertir TTS en generación LLM.

## Verification

- `uv run python -m unittest tests.test_voice -v`, regresiones de ensamblaje,
  historial, IO, grabación/SIP y suite completa con PostgreSQL exclusivo.
- `uv lock --check`, sync frozen, compileall y `git diff --check`.
- Principal: V1–V11 de validación con servicios reales donde corresponda;
  sintético sin Twenty/micrófono. Verificar Langfuse API/UI y audio/correlación,
  dos sesiones, cancelación, fallos, configuración y rollback seguros.
- V12 queda como aceptación humana posterior explícita. Evidencias privadas0600,
  escaneo de secretos y resumen saneado versionado.
