---
title: Users de Langfuse por teléfono de origen entrante
type: feature
ticket: ''
created: 2026-12-03
status: built
baseline_revision: 8a16aacc4f82235dd82667112e1abcea419a0985
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context:
  - sesion2-agentes-voz/agente-python/docs/specs/spec-langfuse-users-telefono/SPEC.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-langfuse-users-telefono/diseno-tecnico.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-langfuse-users-telefono/validacion.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** el usuario quiere agrupar llamadas en Users usando el número de
origen recibido por telefonía, sin que Anita lo pregunte para este tracking.

**Approach:** obtener caller ID del SIP validado, normalizarlo y propagarlo como
userId de observabilidad. Éxito: dos llamadas del mismo número bajo un usuario,
con UUID distintos, IO/tools y audio automático conservados.

## Boundaries & Constraints

**Always:** teléfono explícitamente permitido solo como userId en Langfuse con
login; redacción restante intacta; número opcional internacional, no identidad
autenticada; CID por llamada; flag opt-in/defaultfalse; solo futuras llamadas;
Sol implementa y principal revisa/prueba. VPS tras checks, gate/idle/snapshot,
readiness y reversión; regla propia conserva trunk/cifrado/agente/aleatoriedad.

**Never:** inferir desde diálogo/CRM/metadata/nombre/DID; preguntar para tracking,
reutilizar CID, autorizar por número, contaminar otra llamada, backfill, memoria,
autorrelleno CRM, PII en otros canales Langfuse/baggage/logs de aplicación/journal/
manifest/historial. No Twilio/DNS, nuevas dependencias, compras, carga, hardware,
Twenty real, push/PR automático ni purga de datos previos.

## I/O & Edge-Case Matrix

| Escenario | Entrada/estado | Resultado | Error |
|---|---|---|---|
| Origen | SIP validado con número internacional | userId normalizado estable | CID distinto por llamada |
| Ausencia | oculto/anónimo/local/inválido | sin userId, atención normal | diagnóstico sin número |
| Falso origen | web/consola/metadata/destino/otro trunk | no asignar usuario | controles SIP intactos |
| Concurrencia | dos CIDs y números diferentes | aislamiento en cada observación | filtro final vence inyección |
| Audio | cierre/reinicio/reintento/legacy | userId de raíz validada; legacy vacío | no nueva copia persistente |
| Operación | flag/hide, reapply/rollback | estado coherente en idle | recuperación incierta conserva gate |

</frozen-after-approval>

## Code Map

Rutas relativas al producto `sesion2-agentes-voz/agente-python/`.
- `anita/rooms/sip.py:authenticate/identify`: origen autorizado;
  `SIPIdentity` opcional privado. `anita/rooms/session.py` revalida tras conectar;
  `anita/assistant.py:prepare_history` conduce dato sin persistirlo.
- `anita/config.py`, `.env.example`: flag opt-in. Helper pequeño de normalización
  internacional compartible; no nueva capa de identidad ni dependencia externa.
- `anita/observability/runtime.py:ConversationObservation/CorrelationProcessor`,
  `projection.py:_base`, `integrations/langfuse.py:register/counts/safe_payload`:
  autoridad por CID en memoria y filtro HTTP final. Counts nunca incluye usuario.
- `anita/integrations/langfuse_media.py:trace/recording_payload/publish/verify_observation`,
  `recordings/{processor,purge}.py`: raíz ya devuelve basic.userId; reconsultar por
  intento y conducir en memoria. No cambios DB/manifiesto/tombstones.
- `scripts/telefonia_vps.py:endpoint`: hoy exige hide=true. Nuevo helper scoped
  `scripts/langfuse_users_vps.py` reutiliza mantenimiento/idle/readiness y registra
  estado para reapply. El publicador debe recargar código además del agente.

## Tasks & Acceptance

**Execution:**
- [x] `anita/config.py`, `.env.example`, `anita/rooms/{sip,session}.py`, `anita/assistant.py`:
  flag/origen/normalización y paso privado; testear matriz con números ficticios.
- [x] `anita/observability/{runtime,projection}.py`, `integrations/langfuse.py`:
  user.id autorizado por CID en raíz/nativos/proyección; bloquear otros canales.
- [x] `anita/integrations/langfuse_media.py`, `recordings/{processor,purge}.py`:
  audio/reintentos/retirada toman usuario de raíz sin persistirlo; verificar API.
- [x] `scripts/{telefonia_vps,langfuse_users_vps}.py`: opt-in/reapply, snapshot bajo
  lock, regla propia/flag, reinicio agente/publicador en idle y rollback seguros.
- [x] `tests/test_langfuse_users.py`, regresiones SIP/Langfuse/audio/operación,
  `docs/langfuse-users.md` y política/specs anteriores: pruebas, excepción concreta,
  operación y evidencia saneada. Principal valida API/UI y activación remota.

**Acceptance Criteria:**
- Given mismo origen en dos llamadas, when llegan a Langfuse, then un usuario
  contiene dos sesiones/trazas diferentes y sus observaciones con IO correcto.
- Given otro origen simultáneo o ausencia, when se exporta, then no hereda el
  usuario anterior ni asigna uno inventado, y continúa atención/grabación normal.
- Given cierre y reinicio del publicador, when entrega audio, then mantiene el
  userId de raíz y correlación/hash sin comando manual ni teléfono en manifiesto.
- Given activación y reversión, when finaliza mantenimiento, then flag/regla
  coinciden, procesos están listos y configuración/datos ajenos se conservan.

## Implementation Notes

Plan aprobado por el usuario; GPT-6.1 Sol implementó y el principal verificó con
feedback. Regresión final: 317 tests correctos, sin omisiones, con PostgreSQL
exclusivo y Docker; lock/frozen/compileall/diff y escaneo de claves correctos.
Pruebas reales de ingesta con tareas superpuestas comprobaron igualdad de usuario,
sesiones distintas, ausencia y otro origen separado. Dos llamadas SIP ficticias
usaron Realtime/Eleven/Egress reales y CRM en memoria: diálogo, tres tools y cinco
generaciones por llamada, audio finalized/verified automático; el publicador de
fixture se reinició antes de entregar la primera grabación. Dos audios legacy
sin usuario siguieron verificándose. Users se comprobó visualmente.

Activación VPS de 13 archivos selectivos con hashes revisados y mismo gate:
enable, reapply del endpoint, rollback completo de código/configuración y
reactivación listos; transportes/almacenes y credenciales de aplicación intactos.
U12 también pasó: el usuario completó dos llamadas PSTN desde el mismo teléfono;
API confirmó mismo userId, UUID distintos, cierre sip_bye/closed/synced y ambos
audios finalized/verified sin comando manual. Número, diálogo y grabaciones
humanas permanecen fuera de Git. Evidencia privada en
`verificaciones/langfuse-users-principal/`; resumen en la validación de la spec.
Sin trabajo diferido de esta funcionalidad; sin push ni PR automáticos.

## Plan Change Log

## Review Triage Log

| Hallazgo | Veredicto y ruta | Evidencia |
|---|---|---|
| Q1 · validación de snapshot retiene gate sin mutación | medium · patch · corregido | `change` propagaba la excepción de preflight por `maintenance`; `SIPSettings.load` rechaza nuevas llamadas. Corrección comprobada: liberar gate propio antes de comunicar rechazo previo a mutación y conservarlo ante recuperación incierta; snapshots inexistentes/fuera de alcance no llaman API ni bloquean admisión. |
| P1 · espejo de user.id en metadata | high · patch · corregido | Ingesta real4.90 copió user.id y ambos alias a metadata. Blob técnico generado tras allowlist sobrescribe solo el catch-all; prueba real confirmó teléfono únicamente en userId. |
| P2 · ausencia de usuario como string vacío | high · patch · corregido | API real devuelve userId vacío; comparación previa con None rompía audio web/legacy. Verificador admite solo missing/null/vacío si no hay usuario esperado y exige igualdad exacta en llamadas identificadas. |
| P3 · firma incorrecta del SDK al actualizar regla | high · patch · corregido | Prueba SIP real produjo TypeError antes de mutar. Corregida a update_dispatch_rule(rule_id, rule); test usa autospec del servicio instalado. |

## Design Notes

Usar `user.id` canónico del SDK5.2.0, comprobado contra ingesta4.90.0; no dosalias.
Generar metadata.attributes técnico después del filtro para suprimir el espejo
del teléfono que crea el backend4.90. No aceptar metadata arbitraria del span.
Normalizar solo prefijo explícito+/00 y separadores acotados, resultado
`\+[1-9][0-9]{6,14}`; no inferir país. Un número no verifica al abonado.
La regla actual oculta origen: activar implica hide=false. LiveKit individual
puede incluir caller ID en nombres/logs internos privados; mantener la salida
Langfuse opaca salvo userId, sin prometer anonimato del transporte.

## Verification

- Tests focalizados nuevos y regresión completa con PG exclusivo/Docker,
  sin skips requeridos; `uv lock --check`, frozen/import como servicio,
  compileall y diff-check. Sin actualización de versiones.
- Principal: U1–U11 de la validación; SIP sintético, Realtime/Eleven y Langfuse
  reales donde corresponde, CRM simulado; Users/API/UI, métricas/payload completo,
  identidad simultánea, audio automático y reinicio de publicador de fixture.
- Secretos/PII fuera de su campo, compatibilidad y fallos por prueba causal.
  Activación/reapply/rollback del VPS scoped en idle; U12 PSTN humana posterior.
