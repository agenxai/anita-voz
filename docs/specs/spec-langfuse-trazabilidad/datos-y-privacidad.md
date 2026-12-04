# Datos, ocultación y límites

El usuario eligió conversación y tools con datos personales ocultos. Este anexo
es una restricción del producto, no una activación de envío de datos reales.
El historial local ya autorizado conserva su contenido completo; Langfuse recibe
una proyección distinta, mínima y seudonimizada. No modificar los argumentos que
llegan al modelo/CRM ni los resultados de negocio para redactar la telemetría.

## Política de campos

| Dato | Historial actual | Langfuse local |
|---|---|---|
| UUID de conversación, item/call IDs, trace/span IDs | Se conserva. | Se conserva para correlación. |
| Tipo y UUID de registro Twenty observado | Se conserva. | Referencia opaca; sin identidad autenticada ni URL con credenciales. |
| Nombres/apellidos y finca/empresa identificable | Según historial autorizado. | Sustitución por alias por conversación: `[PERSONA_1]`, `[FINCA_1]`. |
| Teléfonos, correos, documento, dirección, ubicación precisa | Datos pertinentes existentes. | Ocultos, también cuando aparecen dentro de texto, resultados o error. |
| Motivo de consulta, especie, cantidad y hechos no identificables | Se conserva. | Texto redactado útil; ocultar el campo completo si no se puede procesar con seguridad. |
| Tool, estado técnico, certeza de negocio, etapa | Se conserva. | Se conserva; resultado incierto nunca pasa a éxito. |
| Modelo, voz, tiempos, tokens, versión y huella de prompt | Se conserva cuando disponible. | Allowlist técnica; sin prompt completo. |
| Headers, credenciales, entorno, conexión DB, excepciones HTTP crudas | No deben persistirse. | Prohibidos en todo destino de telemetría. |
| Audio, frames, grabaciones y medios | Fuera del alcance. | Prohibidos; sin subida automática de medios. |
| Sala, identidad de participante y nombre del host | Referencias disponibles según historial. | Omitir o sustituir por referencia técnica controlada; nunca usar nombre de sala/persona como session ID. |

Las referencias opacas todavía permiten al operador autorizado volver al CRM.
No llamar a esta proyección anónima ni publicar sesiones/trazas por enlace público.
No fijar `user_id` con nombre, correo, teléfono o un supuesto productor: esta
versión no autentica al interlocutor.

## Fronteras de protección

1. **Spans nativos sin contenido.** Instalar `set_tracer_provider(..., allow_pii=False)` antes de la sesión y desactivar captura GenAI cruda donde corresponda. No usar `allow_pii=True` como atajo para recuperar el texto.
2. **Proyección propia.** Construir únicamente campos permitidos, desde eventos públicos y resultados CRM tipados. Redactar antes de crear atributos Langfuse; conservar el original solo en el historial local autorizado.
3. **Canales auxiliares.** Recursos del provider con valores técnicos explícitos; nombres de spans estáticos. No exportar stdout/logs crudos, eventos arbitrarios, stacktraces, cuerpos HTTP ni recursos autodetectados con argumentos/entorno. Scopes nuevos quedan fuera hasta revisarlos.
4. **Filtro final.** Aplicar allowlist y verificación a todos los atributos que exporte el cliente, con diagnóstico de omisiones. Probar el payload HTTP completo, no solo la tabla que muestra la UI.

LiveKit [elimina atributos completos](https://docs.livekit.io/testing/observability/tracing/),
no entidades dentro del texto. El filtro de secretos de `history.models.sanitize`
no oculta nombres, correos o teléfonos comunes: no reutilizarlo como única medida.

La [guía Langfuse de masking](https://langfuse.com/docs/observability/features/masking)
distingue `mask_otel_spans` de `mask`: el hook moderno cubre atributos de terceros,
pero no cambia nombres, recursos, eventos o links. El hook legacy solo cubre
valores creados por las APIs Langfuse. Ninguno sustituye los pasos anteriores.
El hook de exportación no debe consultar contexto de la llamada, servicios de
red o un LLM para descubrir entidades.

## Redactor local de contenido

El spike eligió spaCy 3.8.11 con `es_core_news_sm` 3.8.0, junto con reglas
estructurales y del español. Presidio fue un candidato; no se añadió otra capa
de dependencias para las mismas entidades. La redacción se ejecuta en un
subproceso terminable y no consulta servicios externos. Contrato:

- Reglas estructurales por campo: nombres, apellidos, teléfono, correo, web/dirección y campos de identificación se sustituyen sin depender de NER. Conservar null, cadenas vacías y tipos; ocultar un valor no equivale a inventar uno presente. Un título de oportunidad no se considera automáticamente nombre de persona.
- Diccionario de entidades por conversación, obtenido del texto y de argumentos/resultados CRM tipados. Permite sustituir una identidad también en respuestas posteriores o anteriores de Anita. No guardar ese diccionario en Langfuse ni compartirlo entre llamadas.
- Detector local en español para nombres/ubicaciones en texto libre, combinado con reglas de presentación/finca, contactos, documentos y números dictados. El modelo y sus dependencias quedan fijados en el proyecto; el corpus incluye identidades previas a tools y contactos repetidos.
- Redacción sobre textos finales reconciliados al cerrar, fuera del recorrido de audio. Alias consistentes dentro de una conversación, sin intentar identificar personas entre llamadas.
- Sustituir segmentos personales concretos; conservar saludo de Anita/BIOS, negativa a compartir contacto, motivo, especie y cantidades. La palabra teléfono/correo/desde, una mayúscula o una entidad NER genérica no justifican ocultar todo el mensaje. Identidades explícitas en campos de persona sí se ocultan aunque coincidan con el nombre de Anita.
- Error, timeout, formato no admitido o entidad residual detectada: sustituir el campo por `[CONTENIDO OMITIDO]`, conservar metadatos/IDs permitidos y registrar `content_withheld` con razón segura. Nunca devolver el original como fallback.

El spike fijó backend/versiones/modelo, límites de tamaño y timeout. Si la
compatibilidad con Python 3.13/entorno declarado o las pruebas de ocultación no
se resuelven, detener la habilitación de contenido y revisar la decisión; no
sustituir silenciosamente el requisito por envío crudo o por una garantía falsa.
Las regex y NER no garantizan reconocer toda identidad posible. La aceptación
comprueba el corpus definido; casos inciertos se omiten y el uso productivo
requiere evaluación adicional de privacidad.

Los números dictados en español, nombres antes de llamar una tool, transcripciones
tardías y contactos repetidos por Anita son casos obligatorios. No basta borrar
claves `telefono` si el mismo dato sigue en `necesidad`, título, texto o resultado
serializado. No usar `eval` sobre un resultado del SDK; si no hay estructura tipada
o formato admitido, ocultar ese campo y conservar su estado.

## Lo que significa «conectar todos los registros»

Significa referencias comprobables entre conversación, ejecuciones, inferencias,
mensajes y objetos comerciales observados. No implica copiar todas las tablas
de Twenty, volver a consultar contactos para enriquecer la traza o instrumentar
el servidor del CRM.

Para una tool que crea una persona y otra que añade el teléfono, conservar ambos
call IDs y el mismo ID de persona. El teléfono queda oculto en Langfuse. Para una
tool rechazada antes de escribir, conservar el error y no inventar un ID de alta.
Para un timeout incierto, conservar la incertidumbre aunque luego se cierre la
llamada. El texto del asistente no demuestra éxito de negocio.

## Datos ya guardados, conservación y borrado

Aplicar a conversaciones nuevas. No enviar la conversación humana anterior ni
hacer backfill del historial al iniciar el servicio. Las pruebas usan entidades
y contactos ficticios; una prueba real requerirá autorización de iniciar audio.

Langfuse tiene almacenamiento y ciclo de eliminación propios. La
[documentación de borrado](https://langfuse.com/docs/administration/data-deletion)
explica eliminación de trazas y de las trazas de una sesión mediante la API.
La purga PostgreSQL existente no borra esos datos. El README/CLI deben advertirlo
y documentar procedimiento separado para desarrollo, incluyendo esperar exportación
y comprobar la ausencia posterior. No prometer una transacción entre destinos.
Los backups/exportaciones también tienen conservación independiente.

No añadir en esta entrega purga automática o retroimportación de sesiones purgadas.
Una futura exportación explícita deberá comprobar tombstones antes de recuperar
contenido y necesitará su propia política. El backend Langfuse puede ingerir de
forma asíncrona; una respuesta HTTP aceptada no acredita eliminación o visibilidad
final inmediata.

Pendientes antes de producción: plazo, responsables, permisos, aviso de conservación,
servidor y procedimiento de supresión entre sistemas. Para desarrollo: UI local
autenticada, proyectos/credenciales separados, datos ficticios y ausencia de
contenido sensible en Git, capturas, reportes compartidos y logs de diagnóstico.


## Excepción de Users por SIP (3 de diciembre de 2026)

Con tracking opt-in, el origen SIP validado puede salir únicamente como `user.id`
OTLP / `userId` Langfuse autenticado. Esta excepción sustituye la prohibición
absoluta anterior (incluido R6 SIP) solo para ese campo; conserva redacción,
UUID por llamada y ausencia de memoria/autoridad por teléfono. `hide=false` puede
exponer caller ID en nombres/logs internos del transporte privado. Véase
[operación y límites](../../langfuse-users.md).
