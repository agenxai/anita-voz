# Diseño técnico de Langfuse

Fecha: 30 de noviembre de 2026. Base: `develop` tras PR #3, commit `aa8ceb9`.
Contrato preparado antes del desarrollo y actualizado con las decisiones del spike.
Las evidencias y sus límites se conservan en `validacion.md`.

## Evidencia y decisión de integración

El [MCP de LiveKit](https://docs.livekit.io/testing/observability/tracing/)
documenta `set_tracer_provider`, OTLP/HTTP y atributos por sesión. El SDK instalado
1.8.13 confirma esas APIs, el filtro `allow_pii` y los IDs de las tools.
Se conservan LiveKit 1.8.13 y OpenTelemetry 1.45.2. El spike fijó Langfuse Python
5.2.0 y servidor 4.90.0; se comprobó Python 3.13.15.

Hay dos rutas oficiales: exportación OTLP directa en la guía LiveKit y
[SDK Langfuse sobre un proveedor compartido](https://langfuse.com/integrations/frameworks/livekit).
Se eligió la segunda por sus APIs de observación, filtrado y soporte del backend,
con un `TracerProvider` por proceso y un solo cliente/exportador Langfuse.
No combinar ambas rutas: duplicaría exportación. Tampoco envolver OpenAI ni
activar instrumentación automática HTTP/SQL para conseguir estas trazas.

El SDK Python v5 requiere servidor Langfuse >=4.59.0, según la
[compatibilidad oficial](https://langfuse.com/self-hosting/upgrade).
La release **v4.90.0** está instalada localmente con imágenes fijadas por digest.
El transporte único pasado al SDK filtra todo el protobuf y usa un intento HTTP
con timeout total; no añade un segundo exportador. No usar tutoriales v2/v3 ni
atribuir al hook `mask_otel_spans` protección de canales que no cubre.

## Identidad y correlación

| Identificador | Origen y uso |
|---|---|
| `conversation_id` | UUID ya creado por Anita; clave del historial y valor de `langfuse.session.id`. |
| `trace_id` | 32 hex de OpenTelemetry; conservar el real, sin convertir el UUID en una traza por sustitución textual. |
| `span_id` | 16 hex por operación; no identifica un registro comercial. |
| `source_item_id` | Mensaje público LiveKit; enlaza la proyección de diálogo y sus revisiones. |
| `tool_call_id` | Invocación del modelo; coincide con `gen_ai.tool.call.id`/`lk.function_tool.id` cuando el SDK los emite. |
| IDs Twenty | Referencias opacas observadas de empresa/persona/oportunidad; no implican identidad autenticada. |

Una [sesión Langfuse](https://langfuse.com/docs/observability/features/sessions)
puede agrupar varias trazas; no exigir una equivalencia artificial de una sola
traza por llamada. La raíz propia principal será `anita.conversation`; toda
traza adicional autorizada llevará el mismo session ID.

Propagar en cada span autorizado `langfuse.session.id`, `anita.conversation_id`,
versión de código, entorno y versión de política. Conservar el
`gen_ai.conversation.id` nativo, cuya semántica es del SDK; Langfuse prioriza
`langfuse.session.id`. Metadatos filtrables requieren el mapping oficial
`langfuse.trace.metadata.*`/`langfuse.observation.metadata.*` y el formato del SDK fijado.

El proveedor LiveKit es global al proceso. No reemplazarlo ni sobrescribir
metadata fija con el último UUID en cada llamada: un worker puede reutilizarse
y los jobs pueden coexistir. Resolver identidad mediante contexto local y mapa
job→conversación; copiarla al span al comenzar. El exportador no debe consultar
el contexto de la llamada desde su hilo. Si falta correlación, omitir el span
con diagnóstico seguro; nunca asignarlo a la última conversación.

Usar APIs públicas OTel de contexto y `get_job_context`/`RunContext` de LiveKit.
No leer `_root_span_context`, modificar procesadores privados o parchear el SDK.
No incluir datos personales ni credenciales en baggage.

## Recorrido y ciclo de vida

1. Cargar configuración de forma explícita; importar módulos o pedir ayuda no abre conexiones.
2. Construir el grabador existente sin ID manual y obtener su UUID público antes de `start`, conservando la continuidad con journal cuando la base esté caída. Inicializar o reutilizar el runtime de telemetría y establecer el contexto de esa conversación antes de `AgentSession.start` y del saludo.
3. Crear la raíz propia mediante APIs OTel públicas. Guardar en metadata de inicio del historial una referencia con session ID, trace ID principal y proyecto configurado, sin credenciales. Si telemetría está desactivada/fallida, conservar UUID y estado sin inventar IDs.
4. Iniciar el historial durable y sus listeners existentes. Instalar la captura de telemetría antes del saludo; las tareas de sesión heredan su contexto, aunque el entrypoint retorne después del saludo.
5. LiveKit produce spans nativos de sesión, turnos, `realtime_inference` y `function_tool`. Estos salen sin contenido crudo. El historial sigue guardando texto y resultados incrementalmente con su contrato actual.
6. Un observer opcional recibe copias acotadas de resultados CRM tipados y las relaciona con `context.function_call.call_id`, API pública comprobada en `voice/events.py`. No cambia schemas, retornos, validaciones ni llamadas HTTP; su fallo se aísla de la tool. Evita reconstruir dicts mediante `eval` de la representación textual del SDK.
7. Al cerrar la sesión, reconciliar finales e interrupciones y drenar primero el historial. Crear la proyección redactada desde el snapshot final y sus entidades, con referencias de item/call y tiempos originales. No hacer NER en callbacks de audio.
8. Terminar las observaciones y la raíz propia y esperar asíncronamente los contadores de entrega de esa conversación dentro del presupuesto. Expirar lo pendiente al agotarlo y registrar diagnóstico de telemetría de forma independiente. Liberar listeners/contextos y finalmente recursos propios. Cancelación y errores no pueden saltarse el cierre del historial.

Mantener `record=False`: en el SDK instalado gobierna la subida de observabilidad
a LiveKit Cloud, sin anular el proveedor propio. No habilitar grabación Cloud ni
audio para obtener Langfuse. La prueba debe verificar el comportamiento efectivo.

El `job_entrypoint` puede comenzar antes de configurar el proveedor; no prometer
capturar bootstrap previo al UUID. El contexto propio debe evitar padres de otra
llamada o referencias heredadas a una traza no exportada.

## Qué se verá

| Registro | Fuente y representación |
|---|---|
| Ejecución del agente | Spans nativos permitidos; nombre técnico estático, tiempos, relaciones y estado. |
| Inferencias Realtime | Span nativo `realtime_inference`, modelo, proveedor y métricas disponibles. |
| Herramientas | Spans técnicos por call ID; proyección redactada con argumentos/resultados, IDs opacos y certeza de negocio conservada. |
| Diálogo | Observaciones propias `anita.dialogue_item`, rol/item/revisión/interrupción y texto redactado. Al cierre, sin inventar pares de turnos cuando no se pueda ordenar. |
| Estado de captura | `unknown`/`partial` y razones del historial; la traza no declara transcripción completa. |
| Referencias CRM | IDs y tipos confirmados; no nuevos fetches, escrituras de correlación ni trazas dentro del servidor Twenty. |

Usar `langfuse.observation.input/output` para el contenido propio ya redactado,
con metadata de origen; no volver a introducir mensajes crudos en atributos
GenAI que el filtro nativo elimina. Las copias propias son `span`, sin tokens ni
modelo añadidos que las conviertan en otra `generation` o invocación `tool`.
La jerarquía nativa conserva el uso técnico una sola vez.
No adjuntar toda la conversación a cada inferencia.

Si existe span técnico de la misma tool, relacionar ambos por call ID; la UI
puede mostrar la operación técnica y su proyección de datos, diferenciadas y
sin contar dos invocaciones de negocio. Tratar finales repetidos y tardíos por
item/revisión; no deduplicar por similitud de texto. Fijar identidades estables
para los reintentos de una misma observación y probar el comportamiento de
reingestión en la versión elegida; no prometer exactamente una vez.

## Referencias en PostgreSQL y consulta

Reutilizar `conversations.metadata` para referencia inicial y un bloque
`observability` de diagnóstico: enabled, session ID, trace principal/proyecto,
versión de política, estado de contenido/exportación, contadores y códigos
seguros. No se necesita de partida otra base ni tabla de transcripciones.
Cualquier cambio de esquema debe justificarse por un caso comprobado.

Actualizar ese bloque opcional con operación acotada del repositorio; un fallo
no revierte ni cambia `capture`, `storage` o `lifecycle` del historial. Si no se
logra guardar el diagnóstico, queda `unverified` y una señal operativa segura;
no reutilizar la política crítica del journal para detener la llamada por un
span perdido. Las referencias de mensajes/tools ya existen en los eventos y
se incluirán también en las observaciones, sin duplicar todo el journal.

Detalle/última/exportación CLI exponen esos IDs y, cuando hay proyecto/base
local válidos, un enlace rotulado como de disponibilidad no verificada. El
enlace no prueba ingestión ni realiza una consulta de red al leer el historial;
no incluye tokens en la URL. La ruta UI se comprobó en el montaje local.
La consulta PostgreSQL debe funcionar aunque Langfuse esté detenido.

## Métricas y significado

El [Data hooks de LiveKit](https://docs.livekit.io/testing/observability/data/)
y el SDK distinguen Realtime de STT→LLM→TTS:

- `RealtimeModelMetrics`: duración, tiempo al primer token de audio y tokens de entrada/salida, incluidos detalles de modalidad/caché cuando estén disponibles.
- `ttft=-1` representa ausencia de audio; conservar disponibilidad, no mostrar una latencia negativa como medición válida.
- No sumar tokens cacheados a input total, ni sumar dos aliases de razonamiento. No duplicar spans nativos con un wrapper OpenAI adicional.
- Los campos `llm_node_ttft`/`tts_node_ttfb` del reporte están vacíos para Realtime. EOU no se emite con detección de turno en servidor. Mostrar no disponible en esos casos.
- Costos solo cuando la combinación de modelo/modalidad/tarifa tenga soporte verificado; indicar estimación/fuente o no disponible. No prometer equivalencia con factura ni latencia de telefonía que todavía no existe.

No redirigir el agente al AI Gateway ni cambiar a una cadena STT/TTS para
obtener métricas. El sistema sigue usando OpenAI directo.

## Disponibilidad, límites y cierre

Telemetría y proyección tienen colas separadas del escritor crítico del historial.
Límites implementados: 2.048 spans, batch 64, intervalo 1 s, hasta 128 items/tools
por conversación (40.000 caracteres por entrada y snapshot de 6 MiB), dos
redactores concurrentes, redactor 3 s, HTTP total 2 s y cierre de observabilidad
5 s. Cada solicitud OTLP se divide por conversación y tamaño serializado, hasta
2 MiB; una entrada excesiva se cuenta como fallida sin descartar las demás.
No son capacidad productiva ni prueba de latencia.

La configuración de batch por sí sola no limita HTTP: el código OTel instalado
indica que `export_timeout_millis` no se pasa al método `export` y `force_flush`
no respeta su argumento de timeout. Por eso el cierre no llama a force_flush ni
crea un hilo que pueda sobrevivir a su cancelación. El batch processor entrega
normalmente; el cierre espera contadores por UUID y expira sus lotes al vencer
el presupuesto restante. El transporte aplica un único intento y timeout total,
sin proxies de entorno, reintentos ni redirecciones. El subproceso de redacción
se termina y recoge si no responde. Al salir el proceso se suprime la cola antes
del drenaje atexit del SDK; queda acotada la solicitud HTTP ya iniciada.

Con tracing desactivado, no inicializar cliente/exportador ni hacer healthcheck.
Si está activado pero inválido/inaccesible, continuar la llamada y guardar el
código de degradación. Saturación, redactor fallido y spans sin identidad producen
contadores/razones, nunca fallback crudo ni bloqueo del historial.

El diagnóstico de exportación distingue `disabled`, `unverified` y `degraded`,
con contadores de spans aceptados por HTTP, fallidos, suprimidos y no verificados;
contenido distingue `pending`, `redacted`, `partial` y `omitted`. Encolado,
`force_flush=True` o HTTP aceptado no significan `ingested`: la prueba consulta
API/UI tras la ingestión asíncrona. No mezclar estas dimensiones con los estados
de captura del historial. Si el SDK no expone confirmación por traza mediante
API pública, conservar `unverified`; la comprobación de llegada se hace por API/UI
fuera del recorrido de audio. Los contadores pertenecen al transporte propio,
no se leen procesadores privados ni se deduce una confirmación del SDK.
Los logs propios de diagnóstico llevan UUID/códigos permitidos, sin payloads SDK.

Primera versión best effort: sin nuevo outbox durable, replay automático o
reconstrucción de spans perdidos tras SIGKILL. PostgreSQL conserva su garantía
propia; un corte puede perder telemetría no exportada y debe quedar como no
verificada. No importar automáticamente conversaciones anteriores.

El fallo de audio de consola seguido en
[issue #1](https://github.com/agenxai/anita-voz/issues/1) permanece separado.
Probar que telemetría no añade esperas o hilos que agraven ese cierre.

## Montaje Docker local

El usuario eligió autoalojado local para desarrollar. La
[guía actual de Compose](https://langfuse.com/self-hosting/deployment/docker-compose)
y el [upstream revisado](https://github.com/langfuse/langfuse/blob/b8bacc5be6d5081f944422e2a8bcd6ce20b2037c/docker-compose.yml)
son v4. Upstream contiene siete servicios. El montaje de Anita usa seis: web,
worker, PostgreSQL, ClickHouse, Redis y MinIO. Omite AI Gateway porque no se usa
para inferencia. PostgreSQL del historial permanece aparte.

Preparar un Compose propio derivado de esa referencia, con tags/digests fijados,
healthchecks, volúmenes y credenciales exclusivos. Revisar recursos del equipo
antes de arrancar; no acreditar HA o dimensionamiento productivo por usar Compose.
No reutilizar Twenty ni `history-postgres`/puerto 55433.

Solo UI/ingesta en `127.0.0.1:3000`. Almacenes en red Docker privada;
consolas auxiliares, si hacen falta, también en loopback. Corregir los bindings
amplios del ejemplo upstream en lugar de copiarlos. El gateway incluido por
upstream no modifica el acceso directo de Anita a OpenAI.

Agente actual en host: base local `http://127.0.0.1:3000`. Si luego está en un
contenedor, usar el nombre/red del servicio; `localhost` sería su contenedor.
El bootstrap crea cuenta/proyecto local y API key pair aleatorios, sin valores de
ejemplo reutilizados. API keys de ingesta no sustituyen autenticación de operadores.

Configuración: habilitación propia `ANITA_OBSERVABILITY_ENABLED`,
`LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, proyecto para
enlaces, entorno, versión de política y límites. Solo `.env.example` con nombres;
secretos reales locales/ignorados, fuera de logs, reportes y prompts. El transporte
usará OTLP HTTP, con configuración de ingestión compatible con v4
(`x-langfuse-ingestion-version: 4` si el camino elegido lo exige). No implementar
headers manuales además de los que administra el cliente sin comprobarlo.

## Reparto modular

| Responsabilidad | Ubicación |
|---|---|
| Runtime, contexto y política de exportación | `anita/observability/runtime.py` |
| Adaptar eventos y proyección de contenido | `anita/history/capture.py` y runtime de observación |
| Datos permitidos y redacción local | `anita/observability/redaction.py` |
| Cliente/proveedor Langfuse/OTel | `anita/integrations/langfuse.py` |
| Ensamblaje y cierre | `anita/assistant.py`, manteniendo código de coordinación |
| Observer CRM tipado opcional | Borde `CRMTools._crm_call`, sin lógica de negocio nueva |
| Referencias/diagnóstico y consulta | Repositorio history y `scripts/historial.py` |
| Redactor terminable y protocolo JSON | `anita/observability/worker.py` |
| Montaje local | `compose.langfuse.yaml`, `scripts/langfuse_local.py` |

Los nombres son propuesta de separación; evitar un nuevo archivo monolítico y
no hacer que el servicio CRM dependa de Langfuse. Las pruebas deben poder inyectar
exportador, redactor y reloj sin credenciales ni audio.
