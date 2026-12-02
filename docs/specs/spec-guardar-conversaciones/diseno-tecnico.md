# Diseño técnico del historial

Fecha: 30 de noviembre de 2026. Alcance confirmado: texto de ambas partes y
acciones de tools; audio después. La propuesta precedió al código; esta versión
refleja la implementación autorizada y sus límites comprobados localmente.

## Punto de partida y cambio implementado

La spec partió de `b51e840`; la implementación parte de la spec versionada en
`64d627c`, rama `feat/guardar-conversaciones`. LiveKit Agents y plugin OpenAI
siguen en **1.8.13**.

| Archivo | Cambio |
|---|---|
| `anita/assistant.py` | Transcripción integrada mediante `AudioTranscription`, captura antes del saludo y limpieza de sesión/recorder/repositorio aun ante cancelación o fallo. |
| `agent.py` | Callback público `on_session_end`; timeouts de cierre de 30 s. Conserva la entrada CLI. |
| `anita/tools/crm.py`, `services/crm.py` | Ocho tools y reglas preservadas. El historial observa resultados e incertidumbre sin repetir operaciones. |
| `anita/config.py` | Configuración de historial y ASR; cargar entorno sigue siendo explícito y los secretos no aparecen en `repr`. |
| `tests/test_history*.py`, `test_assembly.py` | Contrato público, persistencia real, fallos, exportación, migración, concurrencia y limpieza del ensamblaje. |

El historial propio es independiente de Twenty y de la implementación corporativa
de BIOS. Guardarlo no incorpora memoria entre sesiones.

## Recorrido de los datos

1. Crear un `conversation_id` UUID antes del saludo y verificar almacenamiento.
2. Suscribir los eventos públicos de la sesión. El callback copia los campos
   permitidos y encola un evento inmutable; no hace HTTP, SQL ni escritura de disco.
3. Un escritor dedicado guarda un journal local sincronizado y envía a PostgreSQL.
   El journal cubre caídas de la base; no es una nueva cola de mensajes de voz.
4. Una transacción guarda el evento y actualiza sus proyecciones consultables.
5. Al cerrar, drenar, reconciliar con el reporte final y guardar el estado final.
6. El operador consulta PostgreSQL por CLI. El journal pendiente se recupera antes
   de certificar que la vista está sincronizada.

No añadir Redis, Celery, otra inferencia conversacional o una llamada al CRM por
el hecho de registrar un evento.

## Transcripción y eventos LiveKit

Se usa `OPENAI_TRANSCRIPTION_MODEL=gpt-4o-transcribe`, configurable, y
`language=es` mediante el objeto público `openai.types.realtime.AudioTranscription`.
El SDK requiere ese objeto; un diccionario falla al acceder a `.model` en sus
métricas. El modelo conversacional sigue recibiendo y generando audio directamente.

La transcripción de entrada es asíncrona y puede llegar después de la respuesta;
su texto es una aproximación independiente de la interpretación del modelo y se
factura como ASR. No esperar a que termine para que Anita responda.
([OpenAI: eventos Realtime](https://developers.openai.com/api/reference/resources/realtime/server-events)).

| Fuente pública | Uso en la captura |
|---|---|
| `conversation_item_added` | Mensajes comprometidos de usuario y asistente: ID, texto, tiempos y `interrupted`; fuente principal de turnos. |
| `user_input_transcribed` | Finales y revisiones disponibles, correlacionados por `item_id`; los parciales no se muestran como nuevos turnos finales. |
| `tool_execution_updated` | Inicio y terminación de cada tool, incluido error o cancelación. |
| `function_tools_executed` | Reconciliar argumentos y resultados del lote por `call_id`; no asumir que el evento de mensajes incluye las tools. |
| Estados de usuario/agente, `error`, `close` | Actividad, fallos y motivo de cierre. Guardar campos pertinentes, no logs completos. |
| `on_session_end` y `ctx.make_session_report()` | Snapshot final complementario, historial y uso disponibles; generar después del cierre de la sesión. |

Estas APIs están documentadas en [Data hooks](https://docs.livekit.io/testing/observability/data/)
y [Events and error handling](https://docs.livekit.io/reference/agents/events/).
El reporte se construye localmente y admite autoalojamiento; no constituye por sí
solo una base de datos ni asegura que lleguen todas las transcripciones.

### Orden, revisiones e interrupciones

- Guardar `received_seq` creciente por conversación y `received_at` UTC. Son
  orden de recepción, no necesariamente orden de habla.
- Guardar `occurred_at`, origen del tiempo y relaciones de items cuando el SDK
  las exponga. Priorizar tiempos de habla; si solo hay recepción, indicarlo.
- Un final tardío actualiza el turno con el mismo `source_item_id`. Conservar la
  revisión anterior en eventos; no unir mensajes por similitud de texto.
- Exponer el texto del asistente comprometido por LiveKit y su interrupción.
  No copiar como «dicho» toda la respuesta generada antes de reproducirse.
- Marcar texto/reproducción u orden inciertos cuando falte evidencia. Sin audio
  grabado no se certifica exactamente lo que oyó la persona.

En 1.8.13, `UserInputTranscribedEvent` incluye `item_id`; el motor asigna a los
finales de OpenAI el inicio de habla disponible. Se comprobó en el código
instalado, además de consultar la documentación.

### Límite comprobado de la superficie pública

El motor OpenAI de 1.8.13 puede registrar un fallo ASR solo en su logger; si había
texto parcial, puede emitirlo después como final. Por tanto, `is_final=True` y un
reporte de cierre no bastan para certificar cobertura.

La prueba de contrato reproduce esta señal pública indistinguible; no permite
certificar cobertura completa. El cierre normal conserva `unknown` con razón
`sdk_asr_failure_not_fully_observable`; timeout, truncamiento o pérdida conocidos
producen `partial`. Se correlaciona por item cuando existe y se conserva texto
sin correlación como evento, sin inventar IDs de proveedor. No se usan atributos
privados ni se modifica el SDK. La transcripción sintética real complementa estas
pruebas; no demuestra que todos los fallos ASR sean observables.

## Persistencia y recuperación

PostgreSQL es el historial central, con `psycopg` **3.3.9**, pool **3.3.3** y
migración SQL versionada. Se verificó con PostgreSQL 17 en Docker y bases
exclusivas de prueba. El Compose de desarrollo usa volumen propio y puerto
`127.0.0.1:55433`, sin compartir tablas o credenciales con Twenty. No es un
despliegue productivo.

El journal es JSONL saneado por conversación, en un volumen persistente con un
único escritor y propiedad identificable por proceso/worker. No usar `/tmp` ni
el filesystem efímero del contenedor para datos que deban sobrevivir.

| Parámetro implementado | Comportamiento |
|---|---|
| Cola: 1.000 eventos por grabador | Límite explícito; no crecer sin control ni descartar silenciosamente. |
| Sincronización: `fsync` por evento en hilo | Confirmar durabilidad solo tras `fsync`; las escrituras pendientes todavía son volátiles. |
| Journal pendiente: 100 MiB por grabador | Límite de continuidad si PostgreSQL cae; disco lleno termina la captura de forma controlada. |
| Timeout DB: 2 s; reintento con jitter hasta 30 s | Reintentar persistencia sin bloquear audio y sin repetir una tool. |
| Drenaje final: hasta 10 s | Configurar los timeouts del ciclo de cierre por encima del drenaje; si expira, dejar pendiente y recuperar después. |

Son límites iniciales verificados localmente, no capacidad productiva medida.
El `fsync` por evento refuerza el batch propuesto originalmente; el callback solo
encola. Un corte puede perder lo que aún no obtuvo confirmación durable. El
heartbeat se emite cada 15 s. Un cierre cancelado espera la tarea compartida de
limpieza y sus hilos; si el drenaje expira se intenta persistir un marcador
`partial` antes de liberar el lock. Un bloqueo del sistema de archivos puede
retrasar esa limpieza más allá del timeout de drenaje.

- Mantener el mismo `event_id` en cada reintento. Una clave de origen identifica
  evento/item/revisión o fase de tool, para deduplicar también fuentes solapadas.
- PostgreSQL guarda evento y proyección en la misma transacción. Ack local solo
  después del commit; un commit de resultado incierto se reintenta con el mismo ID.
- Checkpoints y rotaciones del journal deben ser atómicos. No retirar un segmento
  hasta comprobar el ack de todos sus eventos.
- En recuperación, tolerar la última línea cortada; conservar y señalar otras
  corrupciones. Recuperar una copia no debe competir con un escritor activo.
- Reanudar únicamente la persistencia: nunca reconstruir ni reejecutar tools.
- Si falla PostgreSQL, continuar mientras el journal funcione. Si fallan journal
  y base o se satura la cola, emitir error operativo sin PII y cerrar la sesión
  controladamente; registrar el hueco si vuelve a haber un destino disponible.
- Un proceso muerto no puede guardar su propio cierre. Mantener heartbeat/lease
  de propietario; la expiración sola no demuestra abandono durante una caída DB.
  Reconciliar como abandonada solo tras verificar propietario inactivo y excluir
  escritores concurrentes. Si no puede verificarse, usar `unknown`; no declarar
  muerto a otro worker sano ni recuperar su journal activo.

La recuperación exige conservar el volumen local si la base no recibió los
eventos. Esta versión no replica el journal ni garantiza supervivencia ante la
pérdida simultánea del volumen y la base. Una consulta debe mostrar cuándo hay
datos pendientes o una señal de vida vencida, aunque el proceso haya muerto.

## Modelo de datos

| Tabla | Campos y reglas principales |
|---|---|
| `conversations` | UUID, canal `console`/`livekit_room`, inicio UTC y evento final con fecha UTC, motivo y estados, referencias LiveKit disponibles, owner/lease, heartbeat, versión SDK/modelo/voz, huella de prompt y revisión de código, último ack y reporte final saneado. |
| `conversation_events` | UUID, conversation FK, clave de origen única dentro de la conversación, `received_seq`, tiempos/origen, tipo, IDs fuente y payload JSONB permitido con versión de esquema. Registro central de eventos. |
| `conversation_turns` | Conversation FK + `source_item_id` únicos, rol, texto vigente, revisión, origen, tiempos de habla/recepción disponibles, interrupción y calidad/cobertura. Proyección de mensajes. |
| `tool_executions` | Conversation FK + `tool_call_id` únicos, nombre, argumentos, inicio/fin, resultado permitido, estado técnico y certeza del resultado de negocio; IDs Twenty devueltos o utilizados. |

`conversation_id` es propio de Anita. `tool_call_id` identifica una invocación
del modelo; no es el ID de la conversación ni el de un registro Twenty. No crear
personas ficticias para completar el historial ni asumir que un teléfono es una
identidad verificada. Las referencias a participante/sala quedan vacías en
consola cuando no existan. No se incluyen claves ajenas a tablas del CRM.

Guardar el JSON de argumentos y resultados permitidos, incluido contacto
comercial pertinente, y registrar explícitamente si se truncó o saneó contenido.
`outcome_unknown` del servicio conserva ese significado aunque la tool haya
terminado con error. Un inicio sin fin después de un corte queda sin resultado
confirmado; no inferir si Twenty alcanzó a escribir.

### Estados separados

| Dimensión | Valores y significado |
|---|---|
| Ciclo de sesión | `active`, `closed`, `abandoned`, `failed`; conservar además razón literal normalizada del SDK. |
| Captura | `pending`, `complete`, `partial`, `unknown`; faltantes e incertidumbres se guardan como razones estructuradas. |
| Almacenamiento | `pending`, `synced`, `degraded`; mostrar último ack/heartbeat, sin confiar ciegamente en el último estado escrito por un proceso muerto. |

`complete` requiere cierre reconciliado sin huecos detectados ni pendientes;
solo expresa cobertura de eventos observables. Si no puede determinarse, usar
`unknown`; un hueco conocido produce `partial`. No convertir `closed` en `WON`
ni deducir éxito de CRM a partir del relato de Anita.

## Organización del código

| Responsabilidad | Ubicación |
|---|---|
| Contratos de eventos, turnos y estados | `anita/history/models.py` |
| Adaptación de eventos públicos LiveKit | `anita/history/capture.py` |
| Ciclo de captura, saneamiento y reconciliación | `anita/services/history.py` |
| Repositorio/pool PostgreSQL | `anita/integrations/history_postgres.py` |
| Journal local y replay | `anita/integrations/history_journal.py` |
| Esquema versionado | `migrations/` |
| Consultas y exportaciones de operador | `scripts/historial.py` |

`assistant.py` y `agent.py` solo ensamblan estas piezas. Pruebas pueden inyectar
repositorio, reloj y journal simulados. Importar módulos no abre la base, carga
credenciales ni inicia audio. No pasar todo `Settings` al grabador o al reporte.

Configuración: URL de base secreta, directorio durable, modelo ASR y
límites anteriores, documentados con ejemplos sin credenciales reales.
Comprobaciones de configuración/almacenamiento deben fallar antes de habilitar
el audio de conversación cuando no haya destino durable utilizable.

## Consulta, exportación y conservación

Interfaz CLI implementada (configuración y ejemplos en el README):

- `uv run python -m scripts.historial migrar`

- `uv run python -m scripts.historial listar --limite 20`
- `uv run python -m scripts.historial ultima`
- `uv run python -m scripts.historial ver <conversation_id>`
- `uv run python -m scripts.historial exportar <conversation_id> --formato markdown --salida <archivo>`
- `uv run python -m scripts.historial recuperar`
- `uv run python -m scripts.historial purgar --antes-de <fecha-UTC> --confirmar`

Los listados se ordenan por inicio UTC e ID para desempatar y admiten límite y
offset. Detalle y exportación usan un snapshot `REPEATABLE READ` para mantener
coherentes estado, turnos, tools y eventos durante commits concurrentes.
La vista y los exports incluyen diálogo, acciones y advertencias de captura y
almacenamiento. Mostrar que una vista PostgreSQL puede estar atrasada si hay
journal sin recuperar. Los comandos de lectura/exportación no llaman proveedores.

El saneamiento ocurre antes de cualquier escritura, incluido journal/reporte y
export. Usar allowlist; no serializar todo el objeto SDK, `Settings`, headers,
errores HTTP crudos, frames o URLs con credenciales. El prompt se identifica por
huella, sin duplicar su contenido en cada conversación. Los logs operativos
usan IDs/códigos, sin texto de la conversación, contactos ni claves.

El historial, journal, volumen y exportaciones se excluyen de Git. Protegerlos
con permisos de operador y mantener PostgreSQL local en red privada. El texto y
los argumentos de negocio seguirán conteniendo datos personales pertinentes:
sanear secretos no equivale a anonimizar la conversación.

La retención queda pendiente de decisión. Preparar purga explícita por fecha,
con transacción y coordinación del journal; un replay posterior no puede
resucitar conversaciones eliminadas. No purgar sesiones activas ni asumir que
un archivo exportado o un backup desaparece al borrar la base. Su conservación
es una política operativa adicional que debe definirse antes del despliegue.

## Fuentes y alcance de la evidencia

Consultadas el 30 de noviembre de 2026:

- [LiveKit: Data hooks](https://docs.livekit.io/testing/observability/data/): eventos, reporte final, autoalojamiento y métricas disponibles.
- [LiveKit: Events and error handling](https://docs.livekit.io/reference/agents/events/): contratos de mensajes, tools y cierre.
- [LiveKit: OpenAI Realtime](https://docs.livekit.io/agents/models/realtime/openai/): plugin directo y configuración de transcripción.
- [LiveKit: Realtime models](https://docs.livekit.io/agents/models/realtime/): retraso de las transcripciones.
- [OpenAI: Realtime server events](https://developers.openai.com/api/reference/resources/realtime/server-events): ASR independiente, IDs, orden asíncrono y errores.
- [OpenAI: Realtime conversations](https://developers.openai.com/api/docs/guides/realtime-conversations): interrupción y truncado de audio pendiente.

Contraste local con `livekit/agents/voice/events.py`, `voice/agent_activity.py`,
`voice/report.py`, `job.py` y `llm/_realtime/openai.py` del SDK 1.8.13. La
verificación de audio sintético y PostgreSQL se documenta en `validacion.md`.
Este trabajo no acredita capacidad, latencia ni carga productiva.
