# Diseño técnico propuesto

Contrato: [requisitos R1…R10](epic-livekit-salas-web.md). Documento de diseño;
las compatibilidades de ejecución y los presupuestos aún requieren validación.

## AD-1 · Componentes y conservación del montaje

| Componente | Responsabilidad y propuesta |
| --- | --- |
| `web/`, starter oficial | Next.js/React adaptado y fijado por SHA; UI y rutas de control/token del mismo origen. Puerto propuesto 127.0.0.1:3002, distinto del Langfuse 3000. |
| LiveKit Server | Salas y audio. Docker, claves propias y `room.auto_create: false`; backend precrea cada sala y elige su configuración. |
| Redis de transporte | Instancia propia para Server/Egress, sin compartir colas/credenciales de Langfuse. |
| Anita Python | AgentServer permanente y job/sesión por llamada; `agent_name=anita-voz`, mismos prompt, voz, ASR, tools y módulos de historial/observabilidad. Inicialmente en host con su entorno actual. |
| Egress | Servicio Docker independiente, captura las pistas y finaliza el original en un bucket privado exclusivo de SeaweedFS; backup local en volumen persistente propio ante fallo de upload. |
| Control durable | Tablas/esquema nuevos y migración aditiva en PostgreSQL del historial. Backend, agente y reconciliador usan contratos acotados; no se alteran tablas internas de Langfuse. |
| Publicador/reconciliador | Servicio Python en host, fuera del job. Revisa tareas, finalización de Egress, archivo y traza; convierte y publica mediante la API actual de medios Langfuse. |
| Almacenes existentes | Historial/journal, SeaweedFS y Langfuse se conservan. MinIO de rollback permanece intacto. |

Despliegue nuevo aditivo con imágenes fijadas por tag+digest, locks y healthchecks.
No usar `latest`, `down -v`, regeneración de claves o arranque de Langfuse sin su
override SeaweedFS. Habilitar redes internas necesarias sin publicar PostgreSQL,
Redis ni administración S3 en interfaces externas.

En Docker Desktop/Mac hay que demostrar ICE y RTP tanto desde navegador host
como desde Egress. HTTP/WebSocket en 7880 no basta para transportar audio. El
spike fija direcciones anunciadas, puertos TCP/UDP y rutas internas; no copiar
`network_mode: host` suponiendo comportamiento Linux. Si el montaje exige ampliar
exposición fuera de localhost, registrar la decisión antes de cambiar ese límite.

## AD-2 · Interfaz oficial y autenticación

Base propuesta: `livekit-examples/agent-starter-react` en
`a9b1d2a6e47a3c1caf179b27da40bbffc4ef83bb`, conservando licencia MIT y procedencia.
Node 24 y pnpm 9.15.9 según esa revisión; congelar lock de la adaptación.

- Adaptar nombre, idioma, aviso de grabación y estados; conservar el diseño de partida sin introducir una consola de desarrollo en el flujo del usuario.
- Usar el endpoint de tokens local. Eliminar fallback al agente de `livekit.com` y no utilizar `LIVEKIT_TOKEN_SERVER_ID`.
- La ruta de tokens de ejemplo no es el contrato final: acepta configuración del cliente, IDs de baja entropía y bloquea producción. Sustituirla por el control descrito aquí.
- Sesión local autenticada, cookie HttpOnly/SameSite y protección CSRF/Origin/Host. Credencial generada en archivo privado; secretos no van al bundle ni al almacenamiento del navegador.
- El backend asigna sala, identidad, agente y metadata. El cliente no puede elegir `conversation_id`, `room_config`, endpoints, nombres de sala o privilegios.
- Token cliente corto, propuesta 60 s para ingreso, limitado a una sala y a publicar micrófono/recibir medios. Escribir permisos explícitos; sin roomCreate, roomAdmin, roomRecord o SIP. Nuevos tokens solo para llamadas propias abiertas.
- Ocultar cámara, pantalla y chat de escritura si no se prueban; negar también esas fuentes de publicación en los grants. La transcripción de lectura sí se conserva.
- Desactivar debug que expone `window.__lk_room` o datos de sesión. Fuentes locales para evitar descargas Google durante build; no agregar analytics de terceros.

En self-host, borrar sala o expulsar participante no garantiza revocar su JWT.
`auto_create: false`, nombres nunca reutilizados, TTL corto y control cerrado
impiden que un token viejo resucite la llamada. Probar este supuesto en la versión
real; cada llamada nueva crea un TokenSource nuevo para evitar su caché anterior.

## AD-3 · Identidad y contratos de control

No cambiar de forma implícita el UUID que hoy crea HistoryRecorder. Hay dos
identificadores distintos con relación explícita:

| Identificador | Emisor y regla |
| --- | --- |
| `call_id` | Backend, UUID opaco antes de crear sala/token; controla el recurso web. |
| `room_name` / `room_sid` | Nombre opaco nuevo por llamada y SID emitido por LiveKit. Sin teléfono, nombre o correo. |
| `participant_identity` | Backend para usuario; identidad real del agente obtenida al conectarse, sin asumir formato interno del SDK. |
| `job_id` / dispatch ID | SDK/LiveKit, una asignación aceptada por llamada; el agente reclama el registro de control. |
| `conversation_id` | HistoryRecorder antes del saludo; el job registra una sola vez su relación con call_id. Browser no lo sustituye. |
| `trace_id` / parent span | ConversationObservation existente; conservar el mismo root y session ID. |
| `recording_id` / observation ID | UUID/ID estable reservado al preparar la captura, ligados al CID y al root antes de publicar. |
| `egress_id` | LiveKit; se persiste en cuanto se conoce y se reconcilia si la respuesta de arranque se pierde. |

La relación se guarda antes de aceptar audio conversacional/saludo. Una llamada
fallida antes de crear sesión puede tener solo call_id: se muestra como fallida,
sin fabricar conversación, root de inferencia o tools. Un segundo job que no
pueda reclamar la misma llamada se cierra sin inferir ni ejecutar CRM.

Crear sala y despachar agente son efectos externos a la transacción de control.
Persistir cada intención antes del request; ante timeout/crash consultar y adoptar
por sala/configuración propias, sin repetir a ciegas. Resolver múltiples
coincidencias como ambiguo y limpiar de forma acotada. La aceptación del job usa
claim/CAS y fencing **antes de abrir Realtime o crear historial/root**. No robar
una llamada por un lease vencido si no se comprobó que su job anterior terminó.

API propuesta, privada al mismo origen:

| Ruta | Contrato |
| --- | --- |
| `POST /api/calls` | Autorización + Idempotency-Key del operador; crea registro durable, sala y un único dispatch. Repetir la misma clave devuelve la misma llamada. |
| `POST /api/calls/{id}/token` | Devuelve `serverUrl` y `participantToken` para esa identidad/sala, solo si la llamada propia admite conexión. |
| `POST /api/calls/{id}/end` | Persiste intención de cierre y trabajo de limpieza antes de responder; idempotente. No espera upload. |
| `GET /api/calls/{id}` | Devuelve estados, IDs y enlace a la traza cuando exista; sin argumentos CRM, JWT, rutas S3 ni URLs firmadas. |
| `POST /api/livekit/events` | Receptor interno de eventos verificados; guarda solo datos permitidos y activa tareas de forma durable. |

Modelo mínimo: `web_calls`, `recording_jobs`, `livekit_events` en esquema propio.
Claves únicas para call_id, sala, CID, recording_id, egress_id y evento cuando se
conozcan; no usar valores vacíos que se confundan entre llamadas. Escrituras de
estado/outbox en una transacción, estados monotónicos y control de concurrencia.
Persistir eventos terminales y datos técnicos relevantes: ListEgress conserva
activos y recientemente terminados, no es un archivo histórico permanente.

## AD-4 · Inicio y transcripciones

1. Usuario autenticado pulsa Hablar después del aviso de grabación. No abrir micrófono ni OpenAI por levantar los servicios o visitar la página.
2. Backend persiste call_id, crea sala opaca con autocreación deshabilitada y despacha una vez `anita-voz` por API. No duplicar dispatch dentro del JWT.
3. Se conectan navegador y Anita. Python crea historial/root y registra sus IDs en el control durable. La sesión inicia sin saludo ni respuesta de negocio todavía.
4. Publicar las pistas necesarias y solicitar Egress con las dos identidades; confirmar ACTIVE y readiness probado. Antes de existir ambos participantes puede haber una espera circular: resolverla en el spike.
5. Liberar saludo y escucha solo cuando se cumpla la barrera de grabación. La UI diferencia Preparando de En conversación. Fallo inicial presenta causa y limpia la llamada; no inicia una charla que aparenta estar grabándose.
6. RoomIO publica `lk.transcription`; el starter consume los mensajes de sesión. Mantener ASR integrado español y salida de texto explícita; no añadir otra ruta STT ni un espejo propio de transcripciones por WebSocket.

La transcripción web es transporte efímero en vivo. El historial durable y su
reconciliación siguen siendo los existentes. Reconectar no acredita replay del
texto anterior; no desarrollar un visor de historial web en esta entrega.
Probar atribución, segmentos finales, interrupciones y ausencia de duplicados.
Se conservan los límites previos: `capture=unknown` por observabilidad ASR
incompleta y inputs de inferencia como contexto observado, no request exacto
interno del servidor Realtime. Una captura Egress completa no los transforma.

## AD-5 · Colgar y disponibilidad

El botón oficial desconecta sin esperar un callback async. Adaptar un único
handler que detenga inmediatamente la publicación y las pistas locales al pulsar
Colgar, sin esperar un fetch. Enviar cierre al backend con timeout corto y
desconectar el navegador aunque el backend no responda; la reconciliación resuelve
la petición perdida. El presupuesto ≤2s incluye backend lento o inaccesible.
Doble clic/reintento es inocuo.

El backend persiste `closing` y trabajo de limpieza. Desconexión del participante
vinculado permite al SDK cerrar esa sesión; mantener `close_on_disconnect`
explícito. Un supervisor atiende las otras razones y verifica cierre del job.
Para terminar desde backend o ante cierre atascado se elimina **la sala propia**,
sin apagar AgentServer, LiveKit Server, Egress o el publicador. No añadir una tool
de negocio para que el modelo decida cuándo el usuario realmente pulsó Colgar.

No exigir que termine una respuesta interrumpida por el usuario: registrar la
interrupción y reconciliar lo observado. Cierre del historial/OTel continúa por
`on_session_end` con presupuestos existentes. No cerrar globalmente el proveedor
OTel por terminar una llamada si el proceso atiende otras.

Solicitar StopEgress por su ID o comprobar que terminó por cierre de sala.
La respuesta StopEgress no equivale a archivo listo. El procesador espera estado
terminal y objeto confirmado, sin mantener el job del agente vivo para subirlo.

`pagehide`/beacon ayudan, pero no son la única prueba. Desconexión servidor,
consulta de participantes/salas y reconciliación tras reinicio resuelven pestaña
cerrada o cliente muerto. Ante corte breve mostrar Reconectando en la misma
sala/identidad/CID sin otro dispatch; un cierre explícito nunca se reconecta.
La ausencia de 45 s es propuesta de laboratorio, comprobada junto al límite de
30 min. Una herramienta CRM en vuelo al cortar se marca incierta si corresponde;
cerrar no deshace una escritura y recuperar audio no repite la tool.

## AD-6 · Captura Egress y compatibilidad de formato

Ruta propuesta: `StartEgress` + `MediaSource` + `AudioConfig`, sin video, con rutas
por identidad: usuario LEFT y Anita RIGHT, `capture_all=false`. No usar modos
dependientes del orden de llegada o `DUAL_CHANNEL_AGENT`, que invierten el
contrato previo. No lanzar el grabador de consola dentro de la sala.

| Etapa | Archivo y condición |
| --- | --- |
| Original | OGG/Opus estéreo producido por Egress en bucket/prefijo privado exclusivo. Hash, tamaño, tiempos, formato y roles verificados. |
| Derivado | WAV PCM16 estéreo 16 kHz, canal0 usuario/canal1 Anita; transformador versionado, proceso terminable, sin mezclar voces. |
| Langfuse | WAV registrado/subido/verificado mediante `LangfuseMedia`, observación técnica `anita.recording` en el root original. |

Egress no proporciona WAV nativo en su contrato de salida actual. Guardar
proveniencia con hashes diferentes para original/derivado; remuestrear audio
con pérdida no puede verificarse por igualdad exacta de muestras, sí por señal,
correlación/tolerancia y roles en fixtures controlados. EGRESS_ACTIVE tampoco
prueba que se capturó la primera sílaba: el saludo completo es un gate de spike.

Manifiesto nuevo versionado para `source=livekit_room`, identidades de control,
egress, objetos esperados y proveniencia. Mantener lector/operación de v1 consola
y synthetic; no ampliar `validate()` de forma permisiva ni atribuir roles falsos
en metadata. La CLI y purga deben distinguir ambas versiones.

Configurar `backup: {prefix: /backup}` de Egress1.15 sin provider y montar un
volumen persistente privado, accesible al recuperador. El código usa ese respaldo
si falla el destino primario; **no lo reenvía solo** cuando S3 se recupera. El
reconciliador debe descubrir/adoptar únicamente el archivo esperado para la
grabación propia, verificar tamaño/hash/decodificación y copiarlo a SeaweedFS,
confirmando la copia antes de liberar el respaldo. Las rutas del evento no son
autoridad para leer archivos arbitrarios. `/backup` queda fuera del temporal del
job, que Egress elimina al terminar incluso con error. La escritura de respaldo
nativa no tiene rename atómico ni fsync: esperar estado terminal y tamaño esperado,
después crear una copia propia privada atómica+fsync+hash antes de considerarla
verificada. Para el recuperador en host, proponer un bind mount privado compartido
con el contenedor; no asumir que un volumen Docker tiene una ruta legible en el
Mac. Precrear raíz 0700 y aplicar umask 077/UID/permisos de ambos procesos;
rechazar symlinks y rutas fuera del destino registrado. El spike comprueba
cuotas, copia en progreso, crash/reinicio y custodia del original. Un timeout de
nuestro request no autoriza matar el handler que aún escribe el backup.
Si no se escribieron bytes en origen o respaldo, no pueden recuperarse: registrar
failed/missing/partial según evidencia, sin declarar conservación perfecta ante
caída del equipo o Egress. Backup, temporales y originales también se purgan.

COMPLETE + archivo válido y fuentes esperadas permite `finalized`; FAILED,
ABORTED o LIMIT_REACHED con audio recuperable queda `partial`, con causa.
Archivo ausente o estado no comprobado nunca completo. Captura de tracks en
Egress no certifica lo escuchado acústicamente por usuario o agente.

Límites propuestos: primero de 30 min o 100 MiB del WAV normalizado; 64.000 B/s
implica aproximadamente 27 min 18 s por tamaño. Configurar límite coherente de
Egress y monitor de sesión; acotar también original comprimido, descarga y spool
total, incluida coexistencia de original/derivado/temporales. Mantener margen
libre y no borrar pendientes para admitir otra llamada. Decodificar en proceso
sin red, con límites de memoria, frames/bytes y deadline; matar y recoger al
superarlos. Presupuesto total por intento de procesamiento: 120 s iniciales.

## AD-7 · Publicador automático y reconciliación

`recording_jobs` existe antes de solicitar la captura y sobrevive al job. El
worker se ejecuta como servicio continuo con polling y leases; reiniciar exige
retomar pendientes automáticamente, sin `scripts.grabaciones procesar` manual.

Estados independientes:

- Llamada: preparing → active → closing → closed; failed/abandoned con causa.
- Captura: starting → active → ending → finalized/partial/failed/missing/unknown.
- Entrega: waiting_capture → waiting_history/trace → normalizing → pending → uploading → published → verified; failed/cancelled/missing_trace con diagnóstico.

Flujo: verificar evento/API terminal → confirmar objeto previsto mediante cliente
S3 → descargar/validar original acotadamente → normalizar/validar WAV → comprobar
historial cerrado y relación de IDs → confirmar root Langfuse → registrar/subir
medio → leer medio y observar SPAN por API v2 → verificar hash y asociación →
marcar verified. Una ingesta aún no visible permanece pendiente, no exitosa.

Reutilizar uploader existente con adaptación tipada. Es válido conservar dos
objetos distintos, original Egress y medio Langfuse, en el mismo SeaweedFS; no
dar por registrada la media solo por subir el primero. No usar External Media
Storage Enterprise ni alterar hosts de URLs firmadas. Publicador en host conserva
el origen local ya configurado; si se contenedoriza después, probar por separado
endpoints internos/externos y firma sin reescrituras.

Propuestas: polling 5 s, un intento de upload/conversión simultáneo por worker,
lease con vencimiento/renovación y exclusión por recording_id, máximo cinco
intentos con backoff existente. Esperas legítimas de Egress/root no consumen
intentos de upload a ciegas. Agotarlos deja estado accionable para reintento
explícito; nunca se oculta como éxito. No prometer exactamente una vez.

No hay idempotency key de StartEgress: persistir intento antes del request. Ante
timeout consultar API por sala exclusiva y configuración técnica propia; adoptar
una coincidencia verificable, tratar múltiples como ambiguo y no arrancar otra
grabación a ciegas. Si no puede determinarse, estado unknown y limpieza acotada.

Webhook válido activa el mismo trabajo que el polling. Si falta, consulta API
de Egress/sala; si llega repetido o fuera de orden no retrocede estados finales.
Al arrancar el servicio reconciliar tareas con leases expirados y salas abiertas.
No depender de que LiveKit retenga indefinidamente el resultado final.

Root todavía no ingerido: espera/reintento acotado. Root borrado o tombstone:
cancelar o missing_trace, sin recrearlo. PG caído: no admitir nuevas llamadas sin
control durable; historial activo mantiene su journal/reglas de fallo existentes.
Caída de Langfuse no causa nuevas inferencias ni bloqueo de frames.

## AD-8 · Seguridad, operación y purga

- WebhookReceiver verifica Authorization/firma sobre body crudo con tamaño máximo. No guardar body, request, EgressInfo, tokens o errores arbitrarios.
- Extraer allowlist de evento/room/egress IDs, estado, tiempos, tamaño y códigos saneados. Contrastar contra control propio; jamás descargar una `location` del evento como URL arbitraria.
- Egress usa credenciales S3 propias y acotadas al bucket de originales; no recibe claves OpenAI, Twenty, Langfuse ni acceso SQL de mantenimiento.
- Original/derivado y registros de control quedan privados e ignorados. Texto Langfuse mantiene redacción vigente; el audio y la transcripción visible al propio usuario son originales y pueden contener PII.
- La UI solo da por disponible el audio tras verificación; no muestra rutas/secretos. Estado de cierre y entrega siguen consultables aunque la llamada ya terminó.
- Purga/cancelación persiste tombstone antes de parar/reconciliar un Egress activo, cancelar leases y retirar original/derivado/backup/temporales. Confirmar estado terminal para evitar que el servicio vuelva a escribir tras borrar.
- El medio Langfuse compartido conserva comprobación de referencias y el mantenimiento limitado existente; no ampliar la excepción SQL a tablas nuevas internas de Langfuse. El original Egress usa claves opacas exclusivas y verificación de pertenencia.
- Conservar diagnóstico sin audio y política manual de retención local vigente; no introducir borrado automático hasta definirlo. Respaldos externos conservan su retención independiente.

Manual de implementación debe documentar arranque/paro de servicios, alta de
config privada, estado de una llamada y de la cola, reintentos agotados, cuotas,
purga, actualización y rollback aditivo. Parar el despliegue es distinto de
colgar una llamada; no usar Ctrl+C como acción de aceptación del cierre web.

## Spike y versiones antes de implementar el recorrido completo

| Pieza | Candidato contrastado; falta demostrar ejecución |
| --- | --- |
| LiveKit Server | v1.13.11, commit `385aa40f9292fe1db8caad87301e4b285b7c198a`; nueva API requiere ≥1.13.5. |
| Egress | v1.15.0, commit `171423b0b3e7c6531de270b16f1db4f7a6bd2084`; fijar digest multiarch y medir audio-only en arm64. |
| SDK Python | Mantener Agents1.8.13 / api1.2.3 / protocol1.1.32, ya contienen nuevos mensajes; validar integración real. |
| Frontend | SHA oficial indicado, Node24, pnpm9.15.9 y lock efectivo; comprobar compatibilidad `lk.transcription`. |

El spike prueba red Mac, readiness sin hablar primero, saludo completo, canales,
StopEgress/objeto final, medio reproducible y consumo de recursos. Si obliga a
cambiar contrato, versiones Python, canales o alcance, registrar ADR y actualizar
spec antes de extender. No declarar estos candidatos ya desplegados.

