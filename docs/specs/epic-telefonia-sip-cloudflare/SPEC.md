# Entrada telefónica SIP para Anita

Estado: **plan aprobado el 2 de diciembre de 2026; implementación en curso**.
GPT-6.1 Sol implementa; el principal revisa y prueba independientemente.
La configuración externa y la aceptación PSTN siguen pendientes.
Rama `feat/telefonia-sip-cloudflare`, creada desde `develop`, revisión
`94886031181c3b01bb73974d03911689e3f2e78a` (salas y audio integrados mediante PR #7).

El usuario autorizó preparar la spec, delegar implementación a GPT-6.1 Sol y que
el principal revise, pruebe y devuelva feedback. Después eligió empezar en el
Mac y pidió comprobar la CLI de Cloudflare. **Aclaración posterior que prevalece:**
sí necesita llamadas desde la red telefónica. El laboratorio SIP privado será una
etapa técnica, no el resultado final. El usuario confirmó después **un número en
Twilio y un servidor en Hostinger**. El acceso SSH y los recursos del VPS ya
se comprobaron. Los accesos privados a Twilio y Cloudflare ya se verificaron por lectura; el
DID tiene Voice y una ruta/trunk existente, y el hostname está libre. Snapshot
privado guardado; todavía no hubo mutaciones ni prueba de red pública.

## Resultado buscado

Una persona marca un número real, el operador entrega una llamada SIP autenticada
e incorpora al interlocutor y a Anita en una sala
propia. Se registran conversación, tools y audio con la misma correlación ya
existente. Colgar finaliza únicamente esa llamada y publica el audio en Langfuse
sin detener el servidor ni ejecutar un comando de publicación.

La etapa local utiliza un cliente SIP sintético y CRM en memoria, sin micrófono
humano ni datos de clientes. La aceptación final requiere una llamada real desde
la red telefónica al número acordado. Una prueba SIP directa no la sustituye.

## Requisitos

- **R1 — Transporte:** servicio LiveKit SIP adicional y opcional, imagen/digest
  fijados tras spike, mismo Server y Redis de transporte. No reutilizar Redis de
  Langfuse. Configuración privada, healthchecks y arranque/paro propios.
- **R2 — Entrada:** inbound trunk autenticado y regla persistente de dispatch;
  adoptar de forma idempotente la sala, el job y el participante SIP auténticos.
  Reservar capacidad y obtener claim antes de OpenAI, historial o efectos CRM.
- **R3 — Continuidad:** identidad y estado durables de llamada, conversación,
  grabación y traza. Reutilizar Egress, SeaweedFS, journal y publicador; audio
  izquierdo del interlocutor y derecho de Anita. Esperar captura activa antes
  del saludo, con los estados parciales/fallidos existentes.
- **R4 — Cierre:** BYE remoto, cierre local y cancelación durante preparación
  terminan solamente su llamada. El servidor permanece disponible y una llamada
  nueva obtiene identidades nuevas. Timeout de red debe distinguirse de BYE.
- **R5 — Conservación:** web, consola, grabaciones v1/v2, OpenAI Realtime,
  prompt/voz/ASR, ocho schemas/reglas CRM, historial, redacción y Messages/IO no
  cambian de comportamiento por activar o desactivar SIP.
- **R6 — Acceso y datos:** aceptar solo trunk/regla autorizados y participante
  realmente SIP; nunca autorizar por caller ID. Los endpoints web no emiten
  tokens para llamadas SIP. No exportar números, headers, SDP, nombres de sala
  sensibles ni secretos como metadata técnica o logs.
- **R7 — Red veraz:** distinguir web/señalización WebSocket de SIP/RTP y del
  transporte WebRTC. Un túnel HTTP no se presenta como publicación UDP. La
  aceptación pública exige prueba desde otra red sobre los endpoints reales.
- **R8 — Red telefónica:** número asociado a inbound trunk y ruta del operador
  hacia nuestro endpoint, comprobados con llamada entrante real, respuesta de
  Anita, colgado y audio en su misma traza. El proveedor/número y el servidor se
  concretan sobre el VPS verificado y el número existente de Twilio. La propuesta
  usa Elastic SIP Trunking con TLS/SRTP y restricciones de origen/destino;
  no requiere comprar otro número ni habilita llamadas salientes.
- **R9 — Despliegue:** piloto nuevo e independiente del Mac en el VPS, con
  almacenes vacíos y claves propias de infraestructura. Mantener Traefik,
  servicios/volúmenes ajenos y el laboratorio local. No migrar datos humanos.
- **R10 — Operación:** certificado público renovable, restricciones de red
  comprobadas y rollback del DNS/número. Una renovación no corta llamadas activas.

## Límites

No comprar número, contratar servicios adicionales/Spectrum, migrar Twenty,
cambiar inferencia, añadir memoria/RAG o declarar producción. No abrir bases,
Redis, S3 o API de control a Internet. No desactivar autenticación ni usar una
regla SIP abierta para facilitar el test. No modificar DNS/túneles existentes
sin inventario, alcance definido y rollback. No publicar grabaciones ni textos
humanos en Git.

## Documentos

- [Diseño técnico](diseno-tecnico.md).
- [Validación y evidencia requerida](validacion.md).
- [Fuentes y estado de herramientas](fuentes.md).
- [Plan BMAD](../epic-livekit-salas-web/plan-telefonia-sip-cloudflare.md).

## Topología propuesta y acceso verificado

SSH verificado como `root@31.97.14.13` con llave dedicada autorizada por el usuario.
Ubuntu 24.04.2 LTS, amd64, 8 CPU, 32 095 MiB de RAM, unos 379 GiB libres;
Docker 28.1.1 y Compose 2.35.1. Hay un contenedor Traefik escuchando en 80/443;
SSH usa 22. UFW está inactivo. El usuario confirmó que no hay firewall Hostinger activo; falta validar la ACL del host y la red externa.
Es capacidad preliminar adecuada para un piloto, no dimensionamiento productivo.

Se propone alojar allí Server, Redis de transporte, SIP, Egress, historial,
Langfuse y SeaweedFS en proyectos/volúmenes nuevos; agente y publicador se ejecutan
como servicios supervisados. Langfuse queda privado y se consulta por túnel SSH.
La web pública no es necesaria para recibir PSTN y queda fuera de esta entrega;
la web local conserva su funcionamiento. Detalle en el diseño técnico.

La zona `agenxai.co` usa servidores DNS de Cloudflare. Se propone
`sip.agenxai.co` → IP del VPS, DNS-only, tras comprobar que el nombre no esté
ocupado. SIP usa TLS/SRTP directos, sin túnel HTTP ni modificaciones a Traefik.

## Insumos para activar el despliegue

1. Acceso privado a Twilio para identificar el número Voice, restricciones de
   cuenta y ruta existente; snapshot/rollback antes de asociarlo al trunk.
2. Token Cloudflare restringido a DNS de `agenxai.co`, identificación de zona y
   correo ACME para DNS/certificado renovable. No enviar tokens por chat.
3. Inspección del firewall Hostinger y prueba externa; acceso SSH no acredita
   que los puertos SIP/SRTP sean alcanzables. No habilitar UFW a ciegas.

Se puede implementar y probar con fixtures antes de recibir estos insumos. No
se declarará PSTN listo por completar solo ese laboratorio. Las llamadas y
pruebas Realtime usan los servicios existentes y sus tarifas normales; no se
contratan productos adicionales. La prueba telefónica final la realiza el usuario.

`cloudflared` 2026.8.3 está instalado. La consulta de túneles no pudo autenticarse
por falta de certificado de login. No se inició login ni se cambiaron DNS/túneles.
El MCP de Cloudflare no está expuesto a esta sesión; el MCP LiveKit sí.


## Excepción de Users por SIP (3 de diciembre de 2026)

Con tracking opt-in, el origen SIP validado puede salir únicamente como `user.id`
OTLP / `userId` Langfuse autenticado. Esta excepción sustituye la prohibición
absoluta anterior (incluido R6 SIP) solo para ese campo; conserva redacción,
UUID por llamada y ausencia de memoria/autoridad por teléfono. `hide=false` puede
exponer caller ID en nombres/logs internos del transporte privado. Véase
[operación y límites](../../langfuse-users.md).
