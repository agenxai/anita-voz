---
title: Entrada SIP de Anita con historial y audio automático
type: feature
ticket: ''
created: 2026-12-02
status: built
baseline_revision: 94886031181c3b01bb73974d03911689e3f2e78a
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context:
  - sesion2-agentes-voz/agente-python/docs/specs/epic-telefonia-sip-cloudflare/SPEC.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-telefonia-sip-cloudflare/diseno-tecnico.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-telefonia-sip-cloudflare/validacion.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Anita atiende desde web; un dispatch SIP directo carece del control,
reserva e identidad que exige su ciclo de conversación y grabación.

**Approach:** servicio SIP autoalojado y adaptador de entrada que adopta la sala
y participante reales y reutiliza el ciclo durable. Éxito final: una persona
marca un número real, habla con Anita, cuelga y obtiene audio automático en la
misma traza, sin apagar el servidor. El fixture SIP es una etapa previa. Esta
aclaración posterior del usuario sustituye sus respuestas iniciales de solo local.
Proveedor confirmado: número existente en Twilio y servidor Hostinger; verificar
VPS, acceso, recursos y estado del número antes de fijar despliegue.

## Boundaries & Constraints

**Always:** cumplir R1–R8 y V1–V15; versiones/digests fijados tras spike;
autenticación y claim antes de modelo/historial/CRM. Preservar web/consola, voz,
Realtime, ocho tools, journal, redacción/Messages/IO y grabaciones previas. El
principal prueba independientemente; GPT-6.1 Sol implementa.

**Never:** comprar número/carrier/Spectrum, crear gasto, cambiar modelo/prompt,
usar Twenty real/micrófono humano en tests, abrir bases/Redis/S3/control, confiar
en caller ID o presentar túnel HTTP como transporte RTP. No publicar datos ni
secretos, borrar recursos ajenos, fusionar PR o exponer servicios sin topología
definida. No interrumpir llamadas activas como limpieza.

## I/O & Edge-Case Matrix

| Escenario | Entrada | Resultado | Error |
|---|---|---|---|
| Entrada | SIP autenticado de trunk/regla permitidos | adopción única, cuota/claim, grabación y saludo | rechazo acotado sin inferencia |
| Duplicado | mismo job/transporte concurrente | mismos IDs, un dueño | no cerrar llamada del dueño |
| Cierre | BYE remoto/local, cancelación | solo su sesión termina; publicador continúa | timeout distinto de BYE |
| Fallos | captura/destino/job caído | estado durable veraz y recuperación propia | sin replay CRM/modelo o raíz inventada |
| Aislamiento | SIP y web simultáneos | conversación/audio privados por llamada | no emitir token web para SIP |

</frozen-after-approval>

## Code Map

Rutas de tareas relativas al producto `sesion2-agentes-voz/agente-python/`.

- `anita/rooms/repository.py`, `migrations/002_rooms.sql`: control web durable;
  extender mediante migración aditiva y adopción SIP, sin rehacer proyecciones.
- `anita/rooms/session.py:room_entrypoint`, `service.py:RoomService._reconcile`:
  metadata.call_id y creación de sala/dispatch actuales dependen de web; añadir
  ruta SIP autenticada y reutilizar readiness, supervisión y cierre común.
- `anita/rooms/livekit.py:Transport.start/matches`, `worker.py:Publisher`:
  identidad dinámica/canales y publicación existentes; conservar efectos/leases.
- `anita/assistant.py:prepare_history`, `anita/observability/`: reutilizar UUID,
  raíz y redacción; solo metadata técnica segura del canal.
- `compose.livekit.yaml`, `scripts/livekit_local.py`, `anita/rooms/config.py`:
  perfil SIP opcional; helper Mac no es instalador VPS. Conservar entorno previo.
- `anita/rooms/worker.py:run`, `compose.langfuse.yaml`, `compose.seaweed.yaml`:
  origen de medios exacto configurable; perfil VPS UI13000/S319090, defaults Mac
  intactos. Forward SSH de ambos puertos para reproducir audio.
- Nuevo `deploy/telefonia/` y `scripts/telefonia_vps.py`: Compose Linux aislado,
  systemd, TLS/DNS-01, firewall scoped, inventario y rollback. No reutilizar red
  externa/MinIO del laboratorio ni cambiar Traefik80/443.

## Tasks & Acceptance

**Execution:**
- [x] `compose.livekit.yaml`, `scripts/sip_local.py`, `sip-infra/` ignorado:
  spike SIP autenticado en Docker Mac, fijar imagen/digest y red efectiva.
- [x] `migrations/003_sip.sql`, `anita/rooms/sip.py`, `repository.py`: origen,
  adopción única, cuota/claim e identidad confiable antes de cualquier sesión.
- [x] `session.py`, `service.py`, `livekit.py`, `assistant.py`: adoptar dispatch,
  participante/readiness/cierre e integrar captura y metadata segura sin duplicar
  inferencia o publicador.
- [x] `scripts/probar_sip.py`, fixture de cliente SIP fijado y `tests/test_sip*.py`:
  recorrer INVITE/audio/BYE reales; negativos, carreras, fallos y aislamiento.
- [x] `docs/sip-local.md`, `.env.example`, `verificaciones/README.md`: operación,
  bootstrap idempotente, evidencia privada, limpieza scoped y rollback.
- [x] `deploy/telefonia/compose.yaml`, `*.service`, `scripts/telefonia_vps.py`:
  instalar/reaplicar proyecto y volúmenes nuevos; agente/publicador supervisados,
  Server/SIP/Egress host-network Linux con API/RTC/webhook privados; probar
  backup y S3. `plan/validate` sin secretos externos, `apply` con prerrequisitos.
- [x] `deploy/telefonia/`, `scripts/telefonia_proveedor.py`: snapshot y cambios
  scoped DNS-only, certificado público renovable, ACL SIP/media, Elastic Secure
  Trunking y DID exacto. No habilitar salientes. Hook drena SIP sin cortar llamadas.
- [x] `docs/telefonia-vps.md`, tests de render/bootstrap y evidencia V16–V18:
  operación, SSH UI+audio, renovación, rollback y prueba PSTN humana final.

**Acceptance Criteria:**
- Given stack local sano, when cliente sintético autenticado conversa y envía
  BYE, then cierre detectado≤5s, aplicación cerrada≤30s y audio≤90s verified≤120s,
  misma conversación/traza, ambos canales, sin publicación manual.
- Given dos SIP y web concurrentes, when termina una, then las otras continúan;
  nueva llamada tiene IDs nuevos sin reiniciar servidor.
- Given rechazo, duplicado, falta de cuota o fallo recuperable, when se procesa,
  then no aparecen inferencias/tools duplicadas, acceso ajeno o éxito ficticio.
- Given SIP desactivado/activado, when corre regresión, then web/historial/tools,
  redacción, publicación y datos previos conservan su contrato.
- Given número/troncal y endpoint aprobados, when usuario llama desde la red
  telefónica y cuelga, then conversación y audio aparecen en la misma traza y
  una llamada posterior funciona. La aceptación no se sustituye por SIP local.
- Given VPS y servicios nuevos, when despliegue se repite y certificado renueva,
  then datos/servicios previos y llamadas activas permanecen; solo SIPTLS/SRTP
  autorizado es público, UI y audio funcionan por SSH, rollback es verificable.

## Implementation Notes

- 2026-12-02: el usuario aprobó continuar con GPT-6.1 Sol y revisión/pruebas
  independientes del principal. Intent congelado. Implementación y fixtures
  locales primero; activación externa requiere revisión e insumos privados.
  Detener solo procesos/servidores iniciados para esta tarea; conservar los
  servicios previos y llamadas activas. No ejecutar SSH/deploy/cambios de cuenta
  desde el implementador; preparar helpers verificables para el principal.

## Plan Change Log

- 2026-12-02, prueba independiente: SIPv1.22.0 autentica Digest407 y resuelve
  trunk/regla pero su token no contiene roomCreate; Server con auto_create=false
  rechaza el join con not found/486. Conservar ese ajuste y la prueba de JWT web
  tras DeleteRoom. Añadir un adaptador de admisión de señalización solo loopback
  para la URL interna de SIP: verifica JWT firmado SIP y allowlists, crea la sala
  exacta/configuración de dispatch antes del join y reenvía únicamente al Server
  fijo. No cambia el RTP ni las rutas del navegador. Spike debe acreditar campos
  firmados suficientes, límites, cancelación y autenticación antes de efectos;
  si no puede hacerlo, declarar incompatibilidad, no relajar el contrato.

- 2026-12-02, prueba independiente de llamadas repetidas/concurrentes: PostgreSQL
  confirmó cinco violaciones de web_calls_participant_identity_key. LiveKit acota
  las identidades de participantes a la sala y puede reutilizarlas entre llamadas
  SIP. La migración003 conserva la unicidad global para web con índice parcial y
  permite identidades SIP repetidas entre salas; sala/transporte/claim siguen
  únicos. Todos los accesos y rutas Egress deben incluir sala. KEEP: autenticar
  hechos nativos, cuota previa, auto_create=false, IDs por llamada y publicación
  durable. Pruebas PG nuevas pasaron; aislamiento de audio real sigue en curso.
- 2026-12-02, diagnóstico de procesos: el SDK usa spawn. Instalar el filtro solo
  en el padre dejaba perder clase/código tras formatear IPC. Usar setup_fnc público
  para instalarlo en cada proceso y preservar únicamente clase, códigos y
  constraints explícitamente permitidos; ninguna excepción SQL cruda. Prueba
  spawn/LogQueueHandler real añadida. Sin cambio de inferencia o tools.

## Review Triage Log

| Hallazgo | Veredicto | Evidencia y ruta |
|---|---|---|
| Quick: cwd de firewall/renovación | high | Las dos unidades llaman `-m scripts.telefonia_vps` sin WorkingDirectory; `package=false` no instala scripts y systemd parte de `/`. Impide arrancar SIP y renovar. El hook manual comparte la dependencia de cwd. Ruta patch: directorio explícito, sin nueva interfaz. |
| Quick: gate tras parada normal | high | ExecStop llama sip_drain, que siempre deja sip-draining; sip_serve no lo limpia y SIPSettings deniega futuras admisiones. Ruta patch: al completar el drenado retirar solo el gate creado por esa invocación; preservar el preexistente de rotación y el de cualquier fallo/timeout. Estado alcanzable demostrado en el flujo restart. |
| Quick: monitor público del agente | high | AgentServer usa host vacío; SDK1.8.13 enlaza todas las interfaces y publica `/worker` en8081; ACL actual no lo bloquea. Ruta patch: host loopback explícito y bloqueo8081 en la tabla propia; no se requiere acceso remoto al monitor. |
| Linux real: secreto SeaweedFS ilegible | high | Imagen4.56 ejecuta su-exec seaweed1000:1000, comprobado contra entrypoint e id; s3.json0600 root era ilegible y el contenedor reiniciaba. Ruta patch: chown solo ese archivo1000:1000 antes de Compose, manteniendo0600. Sol implementó; principal inspeccionó y confirmó lectura por el UID en montaje idéntico y contenedor healthy. |
| Sonda negativa confundía403 con rechazo SRTP | high | Una denegación de ACL/auth no demuestra rechazo de media sin cifrar. Sol limitó evidencia a415/488/606 con positivo previo; timeout/cancelación quedan inconclusos. Principal confirmó488 nativo inmediatamente después de positivo autenticado. |
| Cliente nativo podía abandonar diálogo después del ACK | medium | Una excepción de procesamiento posterior al200 dejaba diálogo sin BYE. Sol añadió cierre best effort acotado2s en finally, preservando error original y evitando duplicar BYE confirmado; tests y sonda real pasaron. |
| Renovación consumía presupuesto de drenado en espera aleatoria | high | Certbot5.10 espera hasta480s antes del hook; timeout2250s podía agotarse con una llamada tardía y drenado hasta2100s. Sol añadió no-random-sleep-on-renew; timer mantiene RandomizedDelaySec3600. La misma opción pasó staging real y prueba dirigida. |

## Design Notes

Los tres patches de Quick fueron implementados por Sol e inspeccionados por el
principal:262/262 tests con PG real,27.158s,sin skips; lock-check, compileall y
diff-check correctos.23 valores privados cotejados contra51 archivos,cero
coincidencias. Ningún hallazgo diferido. El arranque/reinicio efectivo de systemd
y el aislamiento de puertos todavía deben comprobarse en el VPS.

Tras el patch observado en Linux, regresión completa del principal263/263 tests,
31.049s,sin skips. Instalación frozen y Certbot separado completados en el VPS;
reaplicación del stack privado correcta, almacenes healthy y agente/publicador
activos. DNS-only/trunk Secure propios preparados sin asociar número; staging y
certificado público emitidos y verificados. Handshake Mac→VPS TLS1.3 comprobado
con ACL/32 temporal de fixture; audio SRTP y aceptación PSTN siguen pendientes.

Mantener una sola máquina de estados de grabación/publicación. Separar el
adaptador SIP del arranque web; reglas persistentes, no una por llamada. Nombres
de sala SIP pueden contener teléfono: mantenerlos privados y proyectar referencias
opacas. El original es la salida de Egress, no paquetes RTP originales.

VPS comprobado por SSH dedicado: Ubuntu24.04.2 amd64,8CPU/32GB RAM/379GiB libres,
Docker28.1.1/Compose2.35.1. Solo Traefik80/443 activo; SSH22. Se propone alojar
el piloto completo allí sin depender del Mac; sin migrar datos humanos. Riesgo
alto: transporte público, credenciales, firewall y continuidad de grabaciones.
Diseño técnico gobierna R9–R10/V16–V18, puertos, perfiles y drenado.

TwilioElastic no admite Digest inbound: ACL de red+DID, TLS/SRTP REQUIRE.
Digest solo en fixture privado. El usuario confirmó que no hay firewall Hostinger activo; conservar evidencia y comprobar ACL del host.
Insumos externos para activar: acceso privado Twilio (número/configuración actual),
Cloudflare DNS de zona y correo ACME. Los accesos privados Twilio/Cloudflare ya se verificaron por lectura y se guardó snapshot;
no bloquear código/tests por ello ni declarar PSTN aprobado sin V14–V18 reales.
Si la cuenta no admite Elastic, volver a revisar diseño, no cambiar a TwiML
silenciosamente. Sin compras adicionales; pruebas APIs usan tarifas existentes.

## Verification

- `uv run python -m unittest discover -s tests -v`, con PG exclusivo de tests:
  suite completa sin skips al cerrar; durante cambios ejecutar tests pertinentes.
- `uv lock --check`, compileall y `git diff --check`: dependencias/sintaxis/diff.
- Fixture SIP real con Realtime y CRM simulado: principal verifica DB, API
  Langfuse, hash/canales y duración sin escuchar/exportar datos humanos.
- Regresión web existente y build/lint si se toca frontend/configuración pública.

## Matrix Test Audit — principal

Regresión final del principal: **276 tests en27.408s, sin skips**, PostgreSQL
exclusivo real. Lock-check, compileall y diff-check correctos. Log privado
`verificaciones/sip-root-regression-final.log`.

| Fila congelada | Evidencia ejecutada |
|---|---|
| Entrada | SIPAuthorization.test_only_server_kind_attributes_dispatch_authorize; SIPAdoption.test_capacity_refusal_is_terminal_without_conversation; fixture SIP real con Realtime/ASR/Egress, diálogo y tres tools con IO verificados por API. |
| Duplicado | SIPAdoption.test_concurrent_duplicate_one_reservation_claim_and_no_web_claim; test_same_native_identity_simultaneous_rooms_and_later_call; WorkerIsolationFailures.test_rejected_duplicate_and_wrong_room_cannot_end_claimed_call. |
| Cierre | test_signed_sip_webhook_bye_and_disconnect_have_distinct_causes; test_sip_duration_timeout_is_not_bye; prueba BYE remoto/isolation-4 y colgado local real: cliente0.402s, app0.405s, medio13.792s. Cancelación cubierta por test_owner_cancellation_between_intent_and_start_prevents_external_start. |
| Fallos | Suite rooms_failures: uncertain start, job caído/journal propio, PG/normalización/publicación, missing_trace y tombstones; las pruebas pasaron y no repiten modelo/CRM. No se acredita caída de red pública por estos fixtures. |
| Aislamiento | isolation-4 real: dos SIP+web, IDs y marcadores de audio independientes, cierre de una conserva las otras; test_no_token_even_for_same_owner y webhook owned404 para SIP. JWT web vigente rechazado tras DeleteRoom sin recrear sala. |

Pruebas VPS/TLS/SRTP/firewalls/renovación/backup ejecutadas y verificadas por el
principal. La primera llamada PSTN humana ya fue confirmada por el usuario y
closed/sip_bye, historial closed/synced, audio finalized/verified por API y hash:
45.161s, ambos canales activos, siete turnos, cuatro inferencias con IO y ninguna
tool ejecutada. Segunda llamada humana confirmada y verificada:175.001 s,
20 turnos,14 inferencias y4 tools con IO; IDs separados y procesos sin reinicio.
No se reinició el servidor ni ejecutó publicación manual al colgar.


## Evidencia externa y aceptación completada

Sonda nativa opcional pylibsrtp1.1.0 evitó depender del bridge Docker del Mac;
TLS1.3/hostname/trust, Digest,1226paquetes SRTP autenticados sin fallos y BYE.
Negativo inmediato488 sin cifrar; ACL causal sobre misma instancia; diez puertos
privados denegados. Primer fixture Docker sin retorno permanece como resultado
inconcluso de ese cliente, sin atribuirlo a producción.

Renovación staging con llamada activa: gate observado, sin corte, BYE y drenado,
reinicio y TLS válido, gate retirado; timer habilitado. Restart normal idle limpia
gate. Archivo firewall deliberadamente inválido bloqueó arranque SIP, restauración
recuperó TLS; Traefik idéntico. No se reinició el VPS.

Egress contra destino S3 inválido127:9 produjo backup terminal COMPLETE; el
publicador recuperó y publicó sin intervención. Tamaño/hash de backup y S3,
hash/formato/canales/padre/session de audio Langfuse comprobados:14.181s, estéreo
16kHz. Fixture temporal, trunk/regla y ACL/32 retirados; configuración real
restituida y agente registrado. Número Twilio asociado al trunk Secure propio
mediante helper con verificación y snapshot original conservado.

Langfuse sigue privado por SSH13000+19090, sin subdominio web público.
Credenciales/audio/historial/evidencias solo locales ignorados. Suite final tras
ajuste de renovación:276/276tests,27.408s,0skips. Lock,
compileall,diff y escaneo44 valores/220archivos sin coincidencias correctos.


## Resultado de revisión y aceptación

Cambios de código revisados y comprobados, sin hallazgos de código diferidos.
Todas las tareas de ejecución quedaron completadas. Ambas llamadas PSTN humanas
fueron confirmadas y verificadas, incluidos cierre remoto, audio automático y
procesos continuos. El resto de los escenarios conserva el alcance de las
evidencias documentadas, sin afirmar carga productiva ni cobertura acústica perfecta. No reiniciar ni desasociar el número para limpiar fixtures.

Fixture aislado y PostgreSQL de tests del Mac detenidos con volúmenes conservados;
config SIP local original restaurada. Servicios previos de desarrollo y piloto
VPS permanecen activos. El ajuste de renovación fue instalado atómicamente con
hash verificado y sin reiniciar servicios. No hay push ni PR en este paso.


## Cierre de aceptación telefónica — 2 de diciembre de 2026

El usuario confirmó ambas llamadas. El principal verificó la segunda:175.001 s,
20 turnos,14 inferencias y4 herramientas con IO; cierre remoto, audio estéreo
finalized/verified y hash de descarga correcto. Todas las identidades son propias
de cada llamada. Los procesos de agente/SIP/publicador continuaron sin reinicio;
la publicación fue automática. V15 aceptado para el piloto. Evidencia privada
pstn-repeat-acceptance.json; detalle en
[validación](../epic-telefonia-sip-cloudflare/validacion.md#cierre-de-aceptación-telefónica--2-de-diciembre-de-2026).
