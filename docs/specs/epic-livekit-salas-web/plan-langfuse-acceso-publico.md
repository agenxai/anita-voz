---
title: Langfuse accesible por HTTPS con login y audio privado
type: feature
ticket: ''
created: 2026-12-02
status: built
baseline_revision: caa640efeb6a6e9e05b86a304ce9c52054157d1e
route: full
route_source: auto
risk: high
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 1
context:
  - sesion2-agentes-voz/agente-python/docs/specs/spec-langfuse-publico/SPEC.md
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Langfuse y sus audios solo funcionan mediante forwards SSH locales.
El usuario quiere acceso desde Internet y confirmó usuarios autorizados con login.

**Approach:** publicar UI HTTPS y medios firmados en subdominios propios usando
el proxy existente. Éxito: entrar desde otro equipo, ver las llamadas existentes
y reproducir audio; nuevas publicaciones conservan correlación y privacidad.

## Boundaries & Constraints

**Always:** conservar login/usuarios, registro público desactivado, datos y claves;
firmas S3 temporales y CORS exacto; preservar defaults locales y telefonía;
principal revisa/prueba, Sol implementa; gate propio y corte solo tras idle.

**Never:** acceso anónimo a trazas o bucket público, exponer bases/Redis/control,
reiniciar llamadas/Traefik/Server/SIP/Egress, modificar otros DNS o Twilio,
comprar recursos, subir secretos/audio/diálogo, investigar concurrencia o cambiar
modelo/prompt/tools. Sin push/PR automático.

## I/O & Edge-Case Matrix

| Escenario | Entrada | Resultado | Error |
|---|---|---|---|
| Consulta | navegador con/sin sesión | login protege trazas; autorizado ve diálogo/tools/audio | negar acceso privado sin credencial |
| Medios | firma válida/alterada/expirada, Range | objeto del prefijo permitido, hash intacto | negar firma/método/prefijo/origen ajenos |
| Publicación | nuevo audio controlado | PUT y publicación verificada en raíz exacta | estado durable y error explícito |
| Reaplicación | overlay habilitado/ausente/drift | se conserva o falla cerrado | no volver silenciosamente a localhost |
| Corte | llamada/entrega activa, gate ajeno | espera/refusa sin cortar | rollback solo de recursos propios |

</frozen-after-approval>

## Code Map

Rutas relativas al producto `sesion2-agentes-voz/agente-python/`.
- `anita/rooms/config.py:RoomSettings.load`: hoy solo localhost9090/19090;
  añadir HTTPS exacto opt-in. `LangfuseMedia.validate_url` ya compara origen exacto.
- `scripts/telefonia_vps.py:compose/validate`: hash estricto del base y redes
  privadas. Mantener base intacta; integrar override propio validado persistente.
- `deploy/telefonia/compose.yaml`: web/worker fijan NEXTAUTH y medios locales;
  overlay los reemplaza, conservando S3 interno, secretos y redes de almacenes.
- `anita/rooms/worker.py:run`, `recordings/transfer.py`: publicador/PUT existentes;
  reutilizar íntegros, con origen administrativo y reload controlado tras idle.
- `scripts/telefonia_proveedor.py:Providers.request`: cliente DNS acotado existente;
  reutilizar sin acciones Twilio para alta/rollback de dos registros propios.
- `tests/test_sip_infra.py`, `tests/test_rooms*.py`: contratos base, reserva y
  fallos; ampliar sin debilitar privacidad ni alterar infra del Mac.

## Tasks & Acceptance

**Execution:**
- [x] `deploy/langfuse-publico/`: gateway NGINX fijado y overlay, etiquetas únicas,
  red Traefik solo para gateway, puertos privados; Host/URI/query intactos,
  métodos/prefijo acotados, CORS exacto, sin logs/caché sensibles; `nginx -t` real.
- [x] `scripts/langfuse_publico.py`, `scripts/telefonia_vps.py`: plan/render/validate,
  inventario aditivo, overlay persistente, snapshot/DNS scoped y rollback.
  Apply solo VPS autorizado, gate propio y espera de llamadas/entregas; reload
  únicamente web/worker/publicador. No aplicar desde el implementador.
- [x] `anita/rooms/config.py`, `tests/test_langfuse_publico.py`: origen HTTPS exacto
  habilitado explícitamente y defaults intactos; cubrir matriz, merge/drift,
  reaplicación/rollback y gates sin pruebas que solo reflejen sintaxis.
- [x] `docs/langfuse-publico.md`, `verificaciones/README.md`: operación, acceso,
  rollback y evidencia saneada; principal valida red/login/audio y regresión.

**Acceptance Criteria:**
- Given Internet y cuenta autorizada, when abre langfuse.agenxai.co, then HTTPS
  válido y login permiten ver conversación/tools y reproducir los audios previos
  con hash idéntico, sin SSH. Anónimo no puede consultar información privada.
- Given nuevo medio controlado, when publicador termina, then entrega verified
  con subida/descarga públicas firmadas y misma session/raíz/padre.
- Given firma inválida, listado/DELETE u origen CORS ajeno, when solicita medios,
  then rechazo; ninguna credencial o URL firmada aparece en logs/evidencia Git.
- Given reapply o rollback, when se ejecuta con idle, then configuración coherente,
  sin borrar datos ni cambiar procesos de telefonía/Traefik o recursos ajenos.

## Implementation Notes

Re-derivación requerida: añadir pruebas deterministas de admisión pausada antes de su fila, operación de corte en paralelo y renovación concurrente/gate ajeno. Comprobar que no se detiene publicador mientras un stream/admisión está en vuelo, no se adopta durante gate y solo una operación de mantenimiento avanza. Pruebas PG55432 y procesos/gates reales según corresponda. Gateway debe negar ingesta privada por HTTP conservando UI/API de consulta autenticada y media.


Implementación rederivada entregada al principal: addon CLI con inventarios y
DNS scoped; overlay persistente y base intacta; gateway fijado por registry real,
rootless/readonly, bloqueo público OTel/legacy y subrecursos S3; opt-in exacto,
snapshot/rollback de variables y readiness gateway→web. Coordinador compartido
con renovación, gate O_EXCL por inode y leases de admisión/stream entre procesos;
idle DB + salas nativas + sockets3006 estable20s también para runtime anterior.
14 tests dirigidos addon/SIP pasan, incluyendo dos procesos reales con admisión
pausada antes de fila y mantenimiento concurrente. NGINX real -t con imagen
fijada/UID101/readonly pasó; compileall y diff-check pasan. Sin DNS, despliegue,
reinicios ni publicación desde implementador. Regresión completa/PG y aceptación
HTTPS/login/audio corresponden al principal.

## Plan Change Log

- Iteración1: revisión quick confirmó carreras entre admisiones SIP, corte público y renovación. Ampliar implementación fuera del bloque frozen: coordinador compartido de mantenimiento que excluya renovación/corte, gate con propiedad comprobada y accounting/serialización de admisiones en vuelo además de llamadas/entregas DB. Impedir nuevas adopciones durante gate sin cortar streams existentes ni deadlocks. La primera aplicación debe comprobar también conexiones/joins nativos del runtime anterior; no asumir que código recién copiado instrumentó procesos antiguos. Bloquear rutas públicas de ingesta OTel/legacy en gateway.
- KEEP: URLs/host exactos, imagen fijada y arranque rootless probado; overlay/inventario aditivo, defaults locales, endpoints internos, rollback primero privado, DNS scoped, firmas/CORS/no logs, suite287 correcta. Re-derivar preservando estas capacidades. Evitar el estado conocido donde un gate se comprueba una sola vez antes de awaits o una renovación borra un gate que no creó.

## Review Triage Log

| Hallazgo | Veredicto | Ruta | Evidencia |
|---|---|---|---|
| SIP en vuelo invisible al idle | high | bad_plan | `sip_proxy.handle` carga gate antes de `ensure_room`; `session.room_entrypoint` espera identify antes de adopt_sip. El corte puede detener proxy con admisión aún sin fila. Es necesario contar/serializar esas admisiones. |
| Renovación retira gate ajeno | high | bad_plan | `drain_restart` hace touch exist_ok y unlink incondicional; el timer puede coincidir con el nuevo corte. Coordinador de mantenimiento y propiedad del gate deben compartirse. |
| Catch-all expone ingesta OTel | medium | patch, retenido en rederivación | NGINX reenvía `/api/public/otel/v1/traces` y `/api/public/ingestion`. Autenticación no cumple la exigencia explícita de ingesta solo privada. |
| Admisión web no usa barrera | high | patch | POST /calls crea filas/salas sin lease; integrar el mismo coordinador existente en ese caller cierra la carrera demostrada sin nueva superficie pública. |
| Publisher activo antes de escuchar | high | patch | Type=simple declara activo antes de abrir3005/3006; probe de rutas privadas existentes debe acreditar control/proxy reales antes de retirar gate, en apply y rollback. |
| Snapshot enabled previo al lock | medium | patch | value se lee antes del coordinador y se usa al recuperar; mover su lectura al bloqueo evita restaurar estado obsoleto de otra operación. |
| tmpfs YAML separado en cuatro entradas | high | patch, corregido | El primer apply se detuvo antes de URLs por mount inválido. Cadena citada y test Compose real corrigen la causa; gate propio recuperado tras verificar estado privado. |

## Design Notes

Traefik3.6.2, Docker provider, root_default y resolver mytlschallenge TLS-ALPN
observados por SSH. Dos A DNS-only libres: langfuse.agenxai.co y
langfuse-media.agenxai.co. No Tunnel ni permisos nuevos de cuenta. El gateway es
el único puente hacia anita-telefonia_default; no se renombra la red privada.
Conservar Compose base evita invalidar inventarios existentes. Cambios aditivos
y snapshot permiten restaurar URLs privadas. Origen público exacto, endpoints
internos privados; nunca aceptar un host arbitrario para descargar audio.

## Verification

- Tests dirigidos del addon/configuración y NGINX real, luego suite completa con
  PostgreSQL exclusivo; uv lock --check, compileall y git diff --check.
- Principal: HTTPS externo, login/denegación, audio real anterior por hash/Range,
  firma inválida/expirada, rutas/CORS, nuevo PUT/publicación y reaplicación.
- Comparar procesos/puertos antes/después y revisar rollback scoped. Evidencias
  privadas ignoradas; no reutilizar ni exportar diálogo humano como fixture.

## Resultado independiente

287 tests sin skips, con PG exclusivo55432 y ANITA_TEST_DOCKER=true;29.194s.
Lock, compileall y diff-check correctos. Escaneo de229 archivos y37 valores de
credenciales sin coincidencias. Dos revisiones quick: un loop de diseño y
correcciones puntuales resueltos; nada diferido por esta entrega.

HTTPS externo válido en ambos hosts; login existente y cookie Secure/HttpOnly,
API privada401 anónima, ingesta OTel/legacy404. Ambas grabaciones PSTN previas y
un tono nuevo conservan hash, Range y sesión/raíz/padre. Firmas alteradas,
expiradas, sin firma y CORS ajeno rechazados; métodos/prefijos ajenos denegados.
Medio sintético entregado automáticamente por Publisher activo, sin invocar
Processor/subida manual ni abrir micrófono/OpenAI/Twenty. Una solicitud de medios
agotó el límite30s del verificador; con90s se verificaron los11.2MB en28.683s.
No se cambió timeout del producto; Range y la integridad también fueron correctos.

Rollback real restaura URLs privadas antes de retirar gateway; apply e instalador
privado conservan overlay público. Control/proxy responden antes de abrir gate.
POST web real en mantenimiento503 sin fila; renovación concurrente rechazada sin
reiniciar SIP. Agent/SIP/Traefik/Server/Egress y almacenes conservan IDs/inicios;
solo web/worker/publicador fueron recargados. Nueve puertos TCP privados siguen
inaccesibles desde Internet. DNS rollback/reapply propios verificaron resto de
zona intacto. Estado final público habilitado, idle, publicador activo y sin gate.

Matriz auditada: Consulta/Medios en external-proof; Publicación en new-media y
external-proof; Reaplicación en tests addon/Compose y ops-proof real; Corte en
pruebas multiproceso, requests web y exclusión de renovación/ops-proof. Todo
referido es ejecución observada; reportes e IDs permanecen privados e ignorados.
