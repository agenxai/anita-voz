---
title: Users de Langfuse por teléfono de origen entrante
type: feature
ticket: ''
created: 2026-12-03
status: draft
baseline_revision: 8a16aacc4f82235dd82667112e1abcea419a0985
route: full
route_source: auto
risk: high
review: ''
review_source: ''
lenses_ran: []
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
- [ ] `anita/config.py`, `.env.example`, `anita/rooms/{sip,session}.py`, `anita/assistant.py`:
  flag/origen/normalización y paso privado; testear matriz con números ficticios.
- [ ] `anita/observability/{runtime,projection}.py`, `integrations/langfuse.py`:
  user.id autorizado por CID en raíz/nativos/proyección; bloquear otros canales.
- [ ] `anita/integrations/langfuse_media.py`, `recordings/{processor,purge}.py`:
  audio/reintentos/retirada toman usuario de raíz sin persistirlo; verificar API.
- [ ] `scripts/{telefonia_vps,langfuse_users_vps}.py`: opt-in/reapply, snapshot bajo
  lock, regla propia/flag, reinicio agente/publicador en idle y rollback seguros.
- [ ] `tests/test_langfuse_users.py`, regresiones SIP/Langfuse/audio/operación,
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

## Plan Change Log

## Review Triage Log

## Design Notes

Usar `user.id` canónico del SDK5.2.0, por comprobar contra ingesta4.90.0; no dosalias.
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
