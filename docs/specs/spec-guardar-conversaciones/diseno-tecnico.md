# Diseño técnico propuesto

Fecha: 30 de noviembre de 2026. Alcance confirmado: texto de ambas partes y
acciones de tools; audio después. Las decisiones técnicas de este documento se
presentan para revisión antes de programar.

## Punto de partida comprobado

Base `b51e840`, rama `feat/guardar-conversaciones`. `uv.lock` y el entorno local
coinciden en LiveKit Agents y plugin OpenAI **1.8.13**.

| Archivo actual | Evidencia y cambio futuro |
|---|---|
| `anita/assistant.py` | Realtime directo, `input_audio_transcription=None`; crea una sesión por conversación y protege el saludo del ruido. Integrará captura antes del saludo. |
| `agent.py` | Registra `rtc_session` sin callback final. Incorporará finalización manteniendo la entrada CLI. |
| `anita/tools/crm.py` | Ocho tools; no se cambiarán firmas, argumentos ni reglas para añadir historial. |
| `anita/services/crm.py` | Tiene resultados inciertos y bloqueo local de escrituras pendientes. El historial reflejará esos límites sin intentar resolverlos repitiendo operaciones. |
| `anita/config.py` | Carga local de entorno al iniciar, secretos fuera de `repr`; se ampliará conservando ese comportamiento. |
| `tests/test_assembly.py` | Exige transcripción desactivada. Esa expectativa cambiará de forma intencional al implementar. |

No hay PostgreSQL, migraciones, grabador persistente o memoria entre sesiones en
el proyecto actual. El historial de esta aplicación será independiente de Twenty
y de la implementación corporativa de BIOS.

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

Se propone `OPENAI_TRANSCRIPTION_MODEL=gpt-4o-transcribe`, configurable, y
`language=es` mediante la configuración de transcripción aceptada por el SDK.
Verificar acceso y compatibilidad en la prueba inicial. El modelo conversacional
seguirá recibiendo y generando audio directamente.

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

### Riesgo que debe resolver la primera prueba técnica

El motor OpenAI de 1.8.13 puede registrar un fallo ASR solo en su logger; si había
texto parcial, puede emitirlo después como final. Por tanto, `is_final=True` y un
reporte de cierre no bastan para certificar cobertura.

La prueba debe comprobar qué fallos y huecos son detectables con las APIs públicas
y el modelo configurado. Usar estados de habla y transcripciones para señalar
intervalos sin texto; correlacionar por ID cuando exista y no inventar un ID de
proveedor cuando no exista. Si falta señal suficiente, mantener cobertura
`unknown` y documentar el límite. No usar atributos privados ni modificar el SDK
para declarar falsamente que la captura está completa. Resolver el límite o
revisar esta spec antes de prometer cobertura más fuerte.

## Persistencia y recuperación

PostgreSQL será el historial central. Se propone `psycopg` con pool asíncrono y
migraciones SQL versionadas; elegir y fijar versiones al implementar. Una
instancia local Docker con volumen facilitará las pruebas, sin compartir base,
tablas o usuario con Twenty. No se despliega en esta rama de especificación.

El journal será JSONL saneado por conversación, en un volumen persistente con un
único escritor y propiedad identificable por proceso/worker. No usar `/tmp` ni
el filesystem efímero del contenedor para datos que deban sobrevivir.

| Parámetro inicial propuesto | Comportamiento |
|---|---|
| Cola: 1.000 eventos por worker | Límite explícito; no crecer sin control ni descartar silenciosamente. |
| Sincronización: cada 1 s o 50 eventos | Confirmar durabilidad solo tras `fsync`; las escrituras pendientes todavía son volátiles. |
| Journal pendiente: 100 MiB por worker | Límite de continuidad si PostgreSQL cae; disco lleno termina la captura de forma controlada. |
| Timeout DB: 2 s; reintento con jitter hasta 30 s | Reintentar persistencia sin bloquear audio y sin repetir una tool. |
| Drenaje final: hasta 10 s | Configurar los timeouts del ciclo de cierre por encima del drenaje; si expira, dejar pendiente y recuperar después. |

Son valores de diseño para comenzar las pruebas, no capacidad productiva medida.
La sincronización de 1 s es un objetivo de vaciado, no una garantía bajo bloqueo
del sistema; un corte puede perder todo lo que aún no obtuvo confirmación durable.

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

## Modelo de datos propuesto

| Tabla | Campos y reglas principales |
|---|---|
| `conversations` | UUID, canal `console`/`livekit_room`, inicio/fin UTC, motivo y estados, referencias LiveKit disponibles, owner/lease, heartbeat, versión SDK/modelo/voz, huella de prompt y revisión de código, último ack y reporte final saneado. |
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

| Dimensión | Valores propuestos y significado |
|---|---|
| Ciclo de sesión | `active`, `closed`, `abandoned`, `failed`; conservar además razón literal normalizada del SDK. |
| Captura | `pending`, `complete`, `partial`, `unknown`; faltantes e incertidumbres se guardan como razones estructuradas. |
| Almacenamiento | `pending`, `synced`, `degraded`; mostrar último ack/heartbeat, sin confiar ciegamente en el último estado escrito por un proceso muerto. |

`complete` requiere cierre reconciliado sin huecos detectados ni pendientes;
solo expresa cobertura de eventos observables. Si no puede determinarse, usar
`unknown`; un hueco conocido produce `partial`. No convertir `closed` en `WON`
ni deducir éxito de CRM a partir del relato de Anita.

## Organización del código futuro

| Responsabilidad | Ubicación propuesta |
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

Configuración futura: URL de base secreta, directorio durable, modelo ASR y
límites anteriores, documentados con ejemplos sin credenciales reales.
Comprobaciones de configuración/almacenamiento deben fallar antes de habilitar
el audio de conversación cuando no haya destino durable utilizable.

## Consulta, exportación y conservación

Interfaz CLI propuesta; estos comandos **todavía no existen**:

- `uv run python -m scripts.historial listar --limite 20`
- `uv run python -m scripts.historial ultima`
- `uv run python -m scripts.historial ver <conversation_id>`
- `uv run python -m scripts.historial exportar <conversation_id> --formato markdown --salida <archivo>`
- `uv run python -m scripts.historial recuperar`
- `uv run python -m scripts.historial purgar --antes-de <fecha-UTC>`

Ordenar sesiones por inicio UTC e ID para desempatar; limitar y paginar listados.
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
verificación del contrato instalado no constituye una prueba real de la nueva
captura. Este diseño no acredita capacidad, latencia ni carga productiva.
