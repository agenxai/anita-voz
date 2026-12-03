# Diseño técnico

## Recorrido propuesto

Llamada entrante → SIP autenticado → `sip.phoneNumber` normalizado en memoria →
`ConversationObservation` propia del job → raíz y spans con `user.id` → Users.
La sesión conserva su UUID. Egress/publicador mantienen la grabación existente;
el intento de publicación consulta la raíz y recupera su userId, sin otra copia
persistente del teléfono.

## Obtención y normalización

`anita/rooms/sip.py:authenticate` seguirá comprobando sala, participante SIP,
trunk/regla y dispatch antes de interpretar el dato opcional. Ampliar
`SIPIdentity` con número privado `repr=False` y valor por defecto compatible con
fixtures/constructores existentes. No añadirlo a `transport_key` ni a autorización.

Un helper pequeño compartido valida representación internacional: longitud de
entrada acotada, caracteres permitidos y prefijo explícito; elimina solo espacios,
paréntesis y guiones de presentación. `00` pasa a `+`. Resultado cumple
`\+[1-9][0-9]{6,14}`. No resolver SIP URI, dominio, extensiones ni texto libre.
No afirmar validación del abonado ni existencia del número. Un dato rechazado
produce ausencia y diagnóstico técnico sin valor original.

`rooms/session.py` usa la identidad revalidada tras `ctx.connect`, congela su
número para esa conversación y lo pasa explícitamente a `prepare_history`.
El flagfalse, una sesión web o consola ignoran cualquier número suministrado.
El dato no se agrega al `claim`/Control, al contexto del modelo ni al prompt.

## Observaciones y filtro final

Añadir usuario opcional privado a `ConversationObservation` antes de crear su
raíz. Reutilizar `CURRENT`, `_roots` y `CorrelationProcessor` para correlación;
`projection._base` reutiliza la misma identidad. `user.id` es el atributo canónico
SDK5.2.0; probar su mapeo real a userId en servidor4.90.0. No emitir los dos alias.

La identidad autorizada por CID debe llegar al filtro final, que descarta cualquier
user.id recibido del span y adjunta únicamente el usuario registrado para ese CID.
Los campos numéricos, nombres, recursos, eventos y links conservan sus filtros.
Probar el protobuf HTTP completo con datos distintos y spoofing, no solo atributos
antes de exportar. El registro es memoria acotada por conversación y se elimina
al olvidar/expirar; ni `counts` ni diagnostics pueden devolver el número.
No usar baggage que pueda salir hacia OpenAI/Eleven/CRM.

## Grabación, reintento y purga

`LangfuseMedia.trace` ya obtiene raíz con fields core,basic y comprueba CID/traza/
span. Usar `userId` opcional de esa raíz después de validarlo con el mismo helper;
no tomarlo de la observación de audio, de otra raíz o del manifiesto.

Conducir ese valor de forma explícita a `recording_payload`, `publish` y
`verify_observation`. `Processor.process` reconsulta justo antes de publicar;
la purga de audio también. Al reiniciar el publicador se repite la consulta, sin
necesitar el proceso anterior. Root lookup fallido conserva reintentos/errores
actuales; no publicar bajo un usuario inventado. Legacy sinuserId funciona igual.

El verificador exige userId esperado, además de IDs/padre/output actuales. No
persistirlo en manifiesto, asociación backup, catálogo o journal. Purga de audio
no borra usuario/raíz: seguir documentando la supresión independiente en Langfuse.
No ejecutar ninguna purga como parte de estas pruebas.

## Activación y reversión

El flag de agente es opt-in. `telefonia_vps.endpoint` debe reconocer el estado
persistido para crear/verificar la regla; no volver a forzar hide=true al reaplicar
ni adoptar reglas ajenas. Con flagfalse se conserva hide=true. El laboratorio
SIP anterior continúa privado por defecto; su fixture de tracking configura
explícitamente un número ficticio.

Un helper administrativo scoped (propuesto `scripts/langfuse_users_vps.py`) toma
el coordinador existente, espera DB/salas/sockets/entregas idle y verifica
propiedad/estado de la regla, inventario, runtime y unidades. Snapshot dentro del
lock. Actualiza solo la opción hide de esa regla y el flag, conserva IDs/ruta/
cifrado y reinicia agente/publicador después de instalar código revisado.
Readiness incluye worker nuevo registrado/estable, health y control/proxy.

Validar imports y permisos **como usuario anita-voz**. Código legible por servicio;
secretos/snapshots0600. Si una parte falla, restaurar regla/flag/código y readiness
antes de retirar su gate; si la recuperación es incierta, conservarlo y reportar.
No quitar gates ajenos. Reversión afecta futuras llamadas, sin borrar Users.

## Cambios documentales de política

Actualizar de forma explícita la política de privacidad anterior y el requisito
SIP R6: el teléfono origen queda permitido únicamente en userId de Langfuse
cuando tracking está activo; el resto de la proyección permanece redactado.
Documentar el efecto de hide=false en el transporte privado. No reinterpretar
esta excepción como aprobación de identidad autenticada o de memoria comercial.
