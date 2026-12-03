# Users de Langfuse por número de origen telefónico

Estado: implementada, revisada, activada en VPS y validada con dos llamadas PSTN humanas.
Fecha: 3 de diciembre de 2026.
Rama: `feat/langfuse-users-telefono`.
Base: `8a16aacc4f82235dd82667112e1abcea419a0985` (`origin/develop`, PR#8 fusionado).

## Objetivo y decisión del usuario

El usuario quiere que **Users** de Langfuse agrupe las llamadas de Anita usando
como `user_id` el teléfono de origen recibido en la llamada entrante, sin pedirlo
en la conversación. Esta petición autoriza ese número visible en el identificador
de usuario de Langfuse autenticado. Es una excepción concreta a la política
anterior que omitía cualquier teléfono en telemetría; no habilita datos personales
crudos en diálogo, herramientas o metadatos generales.

Resultado: dos llamadas desde el mismo número aparecen bajo un mismo usuario,
con sesiones/conversaciones distintas; otro número aparece separado. Cada llamada
conserva sus mensajes, inferencias, herramientas y grabación.

## Estado base comprobado al preparar la spec

- PR#8 está fusionado en develop. El árbol nuevo parte de esa revisión, sin
  cambiar el agente activo. LiveKit Agents/plugin Eleven1.8.13 y Langfuse
  SDK5.2.0/servidor4.90.0 se conservan.
- MCP LiveKit: `sip.phoneNumber` es origen en inbound;
  `sip.trunkPhoneNumber` es el destino marcado. `HidePhoneNumber` omite el origen.
- Inspección de solo lectura del VPS: una regla propia, tipo individual,
  `hide_phone_number=true`, un trunk, un agente y cifrado requerido. No se leyeron
  atributos ni números de llamadas humanas, ni se cambió la regla.
- `SIPIdentity` no contiene teléfono. Autenticar ya exige SIP único, trunk/regla
  autorizados y concordancia sala/dispatch. No usar caller ID para autorizar.
- El exportador elimina actualmente `user.id`/`langfuse.user.id`. La proyección
  usa contexto por conversación; el publicador de audio verifica su raíz por API.
- SDK Langfuse instalado usa `user.id`; backend documenta también
  `langfuse.user.id`. La API v2 documenta `userId` en campos `basic`.

## Requisitos

1. **Origen de red:** leer solo `sip.phoneNumber` del participante SIP validado,
   después de revalidar al conectar y antes de crear la raíz/saludo. El usuario
   no necesita dictarlo para este tracking. No usar nombre de sala/participante,
   job.metadata, número destino, diálogo, CRM ni cabeceras arbitrarias como fallback.
2. **Normalización:** representar el teléfono en formato internacional con `+`.
   Admitir solo prefijo internacional explícito (`+` o `00`) y separadores de
   presentación acotados; convertir `00` a `+`. No inferir país ni prefijar57 a
   números locales. Validación estructural: entre7 y15 dígitos, primero no cero.
   Vacío/oculto/anónimo/inválido queda sin user_id y no impide atender.
3. **Modelo de identidad:** user_id es el número normalizado, estable entre
   llamadas. session_id sigue siendo conversation_id UUID nuevo por llamada.
   Es una agrupación por caller ID reportado por el operador, no prueba de
   identidad personal ni autorización; un teléfono puede ser compartido.
4. **Propagación:** mismo user_id en raíz, generaciones, tools, spans técnicos,
   diálogo proyectado y observación de audio postcierre. La vista Users y sus
   métricas deben poder consultar esas observaciones, no solo la raíz.
5. **Aislamiento:** número opcional privado por conversación, sin repr ni
   configuración global por usuario. El filtro final solo permite el campo de
   usuario autorizado para su CID; ignora/bloquea inyecciones en otros canales.
   No incluirlo en diagnóstico, counts, journal, historial, manifiesto, nombres
   de span, errores, logs de aplicación, recursos o baggage HTTP.
6. **Audio durable:** recuperar userId desde la raíz existente validada por
   CID/traza/span en cada publicación/reintento y retirada de audio. Mantener
   ese valor solo en memoria del intento. No añadir teléfono a tablas de control
   ni manifiestos. Raíz legacy sin userId mantiene audio sin usuario.
7. **Compatibilidad:** web/consola no tienen caller ID y siguen sin user_id.
   Captura, redacción, Realtime/Eleven, prompt, ocho tools, CRM, correlación,
   publicación automática y tombstones conservan su comportamiento. No introducir
   memoria, autorelleno de contacto CRM ni eliminar preguntas comerciales.
8. **Alcance temporal:** solo llamadas futuras con tracking explícitamente
   habilitado. Sin backfill de llamadas anteriores ni inferencia desde lo hablado.
   Apagar tracking evita nuevas asociaciones, sin borrar las existentes.
9. **Operación:** flag opt-in `ANITA_LANGFUSE_SIP_USER_TRACKING`, defaultfalse.
   El instalador verifica/preserva su estado y la opción de privacidad de su regla.
   Operación administrativa propia con snapshot0600, gate, idle, actualización de
   la regla propia/flag y reinicio de agente/publicador, readiness y rollback.
   No sustituir toda la regla ni perder trunk, cifrado, room_config o aleatoriedad.

## Frontera de privacidad del transporte

Para que aparezca `sip.phoneNumber`, la regla propia necesita
`hide_phone_number=false` cuando se activa esta función. Con el dispatch individual
actual, LiveKit puede incluir el caller ID en identidades/nombres de sala y logs
internos del transporte. No prometer que el número existe únicamente en Users
fuera de Langfuse; esos componentes y su DB/control siguen privados. En la salida
de la aplicación hacia Langfuse los nombres/identidades SIP siguen opacos y la
única excepción es el campo user_id. Los logs de aplicación mantienen el filtro SIP.
No habilitar share público de trazas, nuevos accesos o exposición de bases.

## Límites y aceptación

No cambiar Twilio/DNS/proveedores, añadir APIs por llamada, actualizar dependencias,
comprar servicios, iniciar hardware, generar escrituras Twenty, realizar carga,
push/PR automático ni purgar datos existentes. El teléfono no es una credencial.
La prueba humana posterior verifica caller ID real y agrupación desde PSTN; mocks
no la sustituyen. Antes se prueban números ficticios y servicios reales aislados.

- [Diseño técnico](diseno-tecnico.md).
- [Validación](validacion.md).
- [Fuentes](fuentes.md).
- [Plan BMAD](../epic-livekit-salas-web/plan-langfuse-users-telefono.md).
