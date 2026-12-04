# Diseño técnico — entrada SIP

## Base comprobada

La revisión base es `94886031181c3b01bb73974d03911689e3f2e78a`. El árbol coincide
con la entrega de salas validada. Server 1.13.11, Egress 1.15.0 y Agents 1.8.13
permanecen fijados. SIP v1.22.0 es candidato, no compatibilidad acreditada;
el implementador debe comprobar plataforma, digest y comunicación real antes de
ampliar. La compresión del bus Redis permanece desactivada.

## Transporte y red

SIP usa el mismo Redis de transporte, URL interna de LiveKit y credenciales de
servicio. Su señalización establece la llamada; RTP transporta el audio. La
configuración upstream usa normalmente 5060 UDP/TCP y RTP UDP10000–20000;
TLS5061 es obligatorio en el perfil público. En laboratorio se reserva un rango acotado sin colisiones,
con exposición solo local o red Docker privada, demostrado mediante spike.
No copiar `network_mode: host` de Linux como garantía de funcionamiento en Mac.

El primer tracer usa cliente SIP sintético, autenticación Digest y audio PCMU
desde una red de pruebas controlada. Debe observar INVITE, participante de tipo
SIP, intercambio real de audio y BYE. El cliente del repositorio oficial SIP
puede reutilizarse fijando revisión/licencia; evitar depender de un softphone
con micrófono o instalar software global innecesario.

Si se incluye acceso externo, los endpoints anunciados en SDP deben ser
alcanzables desde el peer. DNS no crea esa conectividad. Cloudflare Tunnel HTTP
puede publicar web y señalización WSS; no resuelve por ese hecho RTP o ICE.
Spectrum→VNet→Tunnel tiene condiciones específicas, origen de puerto único sin
rangos y no reescribe SDP; no se considera solución SIP demostrada ni gratuita.
La aceptación final incluye red telefónica por aclaración posterior del usuario.
El perfil VPS siguiente resuelve también Server/Egress/almacenamiento en el mismo
host; publicar únicamente SIP no bastaría para ese recorrido.

## Twilio y Hostinger confirmados por el usuario

Twilio dispone de número existente; no está aún inspeccionado por la sesión.
La ruta propuesta es Elastic SIP Trunking: número existente asociado a un trunk,
Secure Trunking habilitado y Origination URI
`sip:sip.agenxai.co:5061;transport=tls`. El trunk LiveKit exige SRTP mediante
`SIP_MEDIA_ENCRYPT_REQUIRE`, DID exacto y rangos de origen oficiales comprobados.
La documentación advierte que **Elastic no admite usuario/contraseña inbound**;
no imponer Digest a ese perfil ni confundir sus Credential Lists de salida.
La restricción IP identifica infraestructura Twilio, no al abonado ni al caller;
no acredita identidad para decisiones CRM. El número del interlocutor no es
autorización. El spike comprueba enforcement de ACL en la versión autoalojada.
Verificar capacidad Voice, estado de cuenta,
número, trunk/reglas existentes, autenticación y fuentes SIP/media oficiales.
No añadir salida telefónica si solo se requiere recibir llamadas. Antes de
mutar, guardar snapshot privado de configuración para restaurar exactamente el
número y sus rutas sin afectar otros números o trunks.

TwiML con Digest es una alternativa documentada, no una segunda implementación
en esta entrega. Si la cuenta/número no admite la ruta prevista, documentar el
impedimento y revisar ese cambio de diseño antes de sustituir su flujo. No
cambiar la ruta del número hasta comprobar endpoint/admisión/captura. El usuario
realizará la llamada final; no marcar automáticamente números de terceros.

Hostinger ya se inspeccionó por SSH autorizado: Ubuntu24.04.2 amd64,8CPU,
32095MiB RAM, unos379GiB libres, Docker28.1.1/Compose2.35.1. Solo se encontró
Traefik activo en80/443 y SSH22; UFW inactivo. Falta comprobar reglas del
proveedor y ruta desde otra red. Se conserva Traefik, su red/volúmenes y el SO.
El stack nuevo no utiliza bases de Twenty ni datos/volúmenes del Mac.

El subdominio SIP propuesto se resuelve a la IP pública mediante DNS; su tráfico
no pasa por el proxy HTTP convencional de Cloudflare. Web/WSS pueden publicarse
con TLS/proxy/túnel adecuados. Los nombres definitivos se validan contra DNS
existente, sin sobrescribir registros ajenos. El número Twilio solo se enruta al
endpoint cuando servicio, admisión y grabación hayan pasado el smoke test.

## Perfil VPS aislado

El instalador nuevo `scripts/telefonia_vps.py` tendrá `plan`, `validate`, `apply`,
`status` y rollback scoped. Su fuente versionada vive en `deploy/telefonia/`;
configuración renderizada, inventario y snapshots son privados/ignorados.
Directorio remoto propuesto `/opt/anita-voz`, datos nuevos en
`/var/lib/anita-voz` y env/certificados en `/etc/anita-voz` con permisos mínimos.
No reutilizar `scripts/livekit_local.py` como instalador remoto: genera rutas,
credenciales y redes del laboratorio. Reaplicar no duplica ni borra recursos.

| Componente | Distribución propuesta |
|---|---|
| Server, SIP, Egress | Docker Linux con host networking explícito. API/RTC Server en loopback, alcanzables por SIP/Egress y agente nativo. SIP sí anuncia IP pública para SRTP. No trasladar este modo al Mac. |
| Redis transporte | Contenedor exclusivo, puerto host solo loopback, credenciales/config propias. |
| Agente y control/publicador | Servicios systemd separados con `uv`/lock, WorkingDirectory y rutas absolutas; webhook Server→control loopback. Usuario de servicio; el publicador necesita acceso Docker para la normalización existente, que constituye privilegio administrativo y no se delega a usuarios web. |
| Historial | PostgreSQL exclusivo con volumen nuevo, acceso host loopback. Migraciones aditivas, sin copiar base humana. |
| Langfuse y SeaweedFS | Redes/volúmenes privados nuevos, Seaweed en lugar de MinIO desde arranque. UI loopback13000 y endpoint de medios loopback19090. No iniciar MinIO por heredar el Compose base. |

La combinación resuelve tres fallos del perfil local: `localhost` de un contenedor
bridge no alcanza control3005, el ICE127.0.0.1 no sirve a otros namespaces y
Egress necesita compartir backup con el publicador. Verificar esos tres recorridos
con audio real; un WebSocket conectado no los prueba. Los digests fijados deben
resolver amd64; no asumir que un digest probado en Mac sea multiarch.

`media_origin` del worker será configurable desde configuración administrativa
con validación de origen exacto, manteniendo9090 por defecto. El perfil VPS usa
19090 tanto para firma Langfuse/Seaweed como para su validador; `NEXTAUTH_URL` y
UI usan13000. El acceso de revisión requiere forward SSH de **ambos** puertos
13000 y19090: solo tunelizar UI no permite reproducir URLs firmadas de audio.
No redirigir medios al bucket local del Mac ni abrir S3 públicamente. No hace
falta flexibilizar URLs del frontend web, que no se despliega en esta fase.

### Exposición, certificados y rollback

Solo se añaden TCP5061 y un rango SRTP UDP acotado (propuesta10000–10199,
validado en spike) desde las fuentes oficiales SIP/media Twilio necesarias.
No se publican5060, API/RTC LiveKit, Redis, Postgres, Langfuse, S3 o control.
Guardar snapshot de reglas host/proveedor; comprobar enforcement real incluyendo
Docker, conservar SSH22 y80/443 y no habilitar/resetear UFW a ciegas. Un origen
no autorizado y media sin cifrar deben rechazarse. El laboratorio usa sus ACL
privadas y Digest, sin relajar el perfil público para facilitar tests.

`sip.agenxai.co` usa A DNS-only al VPS, sin AAAA hasta demostrar IPv6 y sus
restricciones. Inspeccionar colisiones y guardar valor previo; sin credenciales
DNS se puede validar la plantilla, pero no afirmar que el endpoint está listo.
Certbot con plugin Cloudflare fijado emite certificado público RSA2048 mediante
DNS-01, con token limitado a DNS de la zona y credencial0600. No ocupa80/443,
no lee claves Traefik y no usa OriginCA como certificado público de Twilio.

SIPv1.22.0 admite TLS1.2 y rutas cert/key pero carga la pareja al arrancar;
no asumir hot reload. Montar correctamente cadena/clave (incluido `archive/`
si se usan enlaces Certbot), validar hostname/cadena y probar renovación staging.
El deploy-hook bloquea nuevas admisiones y drena únicamente SIP con SIGTERM,
sin SIGINT ni timeout Docker10s que corte llamadas. Plazo superior al máximo
configurado de llamada; si no drena, pospone y alerta sin forzar ni sustituir
certificado funcional. Reanudar admisión tras handshake válido; conservar pareja
anterior y rollback. Probar una llamada concurrente con renovación.

Antes del corte guardar configuración privada del número/trunk y preparar su
restauración exacta. Aplicar primero servicios/red/certificado y smoke test;
después asociar solo el número acordado. Reutilizar selectivamente OpenAI/Twenty
ya autorizados, por SSH y sin imprimirlos; generar claves nuevas para el resto.
No copiar archivos env completos, DB, audios o identidades de desarrollo.

## Entrada al control durable

Hoy `Control.create` es invocado por la web y persiste `call_id`, room_name e
identidad del navegador. `room_entrypoint` exige ese call_id en job.metadata;
`Control.claim` requiere reserva previa y sala exacta. `RoomService` intenta crear
o adoptar sala/dispatch con metadata del flujo web. Por eso un dispatch SIP nativo
no es suficiente para iniciar la aplicación correctamente.

Agregar un adaptador SIP pequeño junto al paquete `anita/rooms`, con migración
aditiva `003_sip.sql` y origen `web|sip`. Debe:

1. El spike identifica los campos públicos exactos disponibles en las versiones
   fijadas: tipo SIP, trunk, regla, SIP call ID y job/dispatch; qué llega antes y
   después de `ctx.connect`, sin iniciar Realtime. Identificar el participante
   mediante APIs públicas del servidor y correlación confiable; si falta se
   rechaza. Metadata arbitraria o teléfono no prueban identidad.
2. Adoptar la sala y el dispatch nativos, sin recrearlos. Persistir una asociación
   única por identidad de transporte confiable; generar UUID opaco de llamada.
3. Reservar cuota, adoptar/obtener claim de job y fijar participante real antes
   de crear sesión OpenAI, historial o tools. Duplicados concurrentes no generan
   dos conversaciones; un job rechazado no cierra al propietario.
4. Entrar en el flujo común de `prepare_history`, `RoomManifest` y supervisor.
   Debe existir tarea de captura durable antes de permitir saludo/input.

BYE/desaparición entre creación nativa y adopción, o entre claim e historial,
deja control terminal y libera reserva sin abrir una sesión OpenAI. Un job
rechazado no limpia la sala del dueño ni crea una conversación ficticia.

No crear reglas nuevas por cada llamada. La regla individual oficial puede
incorporar el número en room.name; tratar nombres e identidades de transporte
como potencialmente sensibles. Guardar solo lo imprescindible en control privado
y exportar referencias opacas. `prepare_history` incluye hoy room.name: revisar
metadata de historial, journal, manifiesto, spans nativos, proyección Langfuse y
evidencia para que no lo difundan como atributo técnico. Un fixture con números
ficticios debe comprobar todos esos canales. La alternativa de `callee` con UUID en SIP To
requiere control del destino: no suponerla disponible en cualquier carrier.

## Conversación, cierre y publicación

Reutilizar `Transport.start/matches` con identidad SIP persistida: LEFT usuario,
RIGHT Anita. Conservar readiness EgressACTIVE y el saludo antes de habilitar
entrada. El OGG es el original producido por Egress; no afirmar que conserva los
paquetes RTP originales ni que sobremuestrear telefonía mejora su calidad.

BYE remoto debe cerrar la sesión y registrar intención de cierre; cierre local
elimina únicamente la sala propia y debe provocar fin SIP, observado en el cliente;
`session.aclose()` por sí solo no lo demuestra. Si falla la API de eliminación,
conservar intención durable, reintento acotado y estado incierto sin declarar BYE
confirmado. Reconciliación resuelve
Egress terminal y Publisher procesa/publica automáticamente tras historial/root.
Conservar leases, reservas, fencing, tombstones, recuperación y estados inciertos.
No repetir modelo/CRM ni fabricar raíz si falta al recuperar. Separar cancelación
previa a conversación, BYE normal, timeout de media y caída de job.

## Configuración y operación

SIP queda desactivado por defecto. Crear configuración/env de ejemplo sin claves,
helper de bootstrap/inspección/limpieza scoped e inventario de IDs creados. El
spike comprueba crear/listar/eliminar trunk y regla mediante SDK/API instalados,
además de la imagen SIP y RTP/SDP efectivamente alcanzables en Docker Mac. No
borrar trunks/reglas ajenos ni reutilizar una cuenta externa implícitamente.
Separar URL interna Server de URL pública de navegador si se habilita esa fase;
mantener API de control, PostgreSQL, Redis y almacenamiento privados.

Los tests automáticos usan DB aislada, CRM en memoria y audio ficticio. La prueba
final por operador utilizará el número aprobado y participación expresa del
usuario. PCAP, SDP y headers crudos quedan privados/ignorados; solo se publican
reportes saneados. No
interrumpir llamadas activas ni apagar servicios existentes como limpieza. La
activación humana/operador se hace después de revisión y prueba técnica, con
instrucciones explícitas; no abrir micrófono automáticamente.
