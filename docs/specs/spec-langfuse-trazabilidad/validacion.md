# Validación y secuencia de implementación

La implementación autorizada se verificó el 30 de noviembre de 2026 mediante
revisión independiente, PostgreSQL aislado, HTTP de captura, Docker/API/UI y
audio ficticio hacia OpenAI. Las evidencias finales se detallan al final; las
95 pruebas anteriores del historial son línea base y la conversación humana
previa nunca se utilizó para probar ni poblar Langfuse.

## Secuencia aplicada

1. **Spike de compatibilidad y privacidad sin datos reales.** Fijar servidor/SDK/OTel y redactor local. Con exportador en memoria/HTTP de captura, comprobar spans nativos con `record=False`, root/contexto por job, filtro de PII y formato de proyección propia. Verificar su UI después del montaje local. Medir timeouts/reintentos efectivos. Si falla una propiedad central, actualizar la spec antes de seguir.
2. **Montaje local aislado.** Derivar Compose de la referencia documentada, fijar imágenes, revisar recursos y bindings, generar secretos locales y crear proyecto/key pair. Verificar UI/ingesta autenticadas y volumen tras reinicio. Sin tocar las bases de historial o Twenty.
3. **Runtime y proyección modular.** Proveedor/cliente por proceso, contexto por conversación, observer CRM opcional, redacción y colas separadas. Preservar schemas, prompt y reglas de negocio.
4. **Referencias y operación.** Metadata del historial y consulta CLI, diagnósticos de exportación/contenido, configuración y ejemplos; documentar retención y eliminación separadas.
5. **Verificación independiente.** Regresión de historial/CRM, dos sesiones, fallos, audio sintético Realtime con CRM simulado y lectura desde nuevo proceso. Una conversación humana solo si el usuario vuelve a solicitarla.

La instrucción posterior de desarrollar autorizó el montaje local y estas
pruebas. Se mantuvieron fuera micrófono, Twenty real, telefonía y producción.

## Matriz de aceptación

| Caso | Evidencia exigida | CAP |
|---|---|---|
| Dos conversaciones, incluso en proceso reutilizado/concurrente | IDs separados en todos los spans y PostgreSQL; sin metadata heredada de la última llamada. | 1, 5 |
| Raíz y ciclo de vida | Contexto propio antes de saludo; hijos/callbacks relacionados; limpieza al terminar o cancelar, sin APIs privadas. | 1, 2 |
| `record=False` y backend propio | Spans recibidos por exportador/Langfuse sin habilitar audio ni exportación Cloud. | 2, 6 |
| Conversación y transcripción tardía | Proyección redactada con mismos items, revisión y orden sustentado; interrupción/reproducción incierta conservadas. | 1, 3 |
| Teléfono después del alta | Crear y actualizar sobre mismo ID; ambos call IDs consultables, dato personal ausente del payload exportado. | 1–3 |
| Tool rechazada, error, cancelación y timeout incierto | Estados comparables con historial; no ID inventado ni éxito deducido del cierre; ningún reintento CRM por fallo de tracing. | 2, 5 |
| SDK emite contenido duplicado | Ausencia de PII en `lk.pii.*`, GenAI, metadata, nombres, recursos, eventos, status/stacktrace y links; un filtro aislado de atributos no basta. | 3 |
| Contacto/identidad en español | Fixtures con correo, celular colombiano en dígitos y dictado, documento, nombre/apellido, finca y dirección, también antes de tools y en voz de Anita. Valores originales ausentes. | 3 |
| Redactor devuelve error, timeout o estructura desconocida | Campo omitido y razón visible; nunca envío original; llamada e historial no afectados. | 3, 5 |
| Secretos señuelo | Claves, Authorization, DSN, URLs con credenciales y errores HTTP crudos ausentes de todo payload/red/diagnóstico, aunque estén anidados. | 3 |
| Realtime y consumo | Span nativo correcto, token/modalidad/caché sin doble conteo; métricas no disponibles y costos no soportados explícitos. | 4 |
| DB del historial inicialmente caída | Journal sigue operativo; preparar identidad/telemetría no impide ese fallback. | 1, 5 |
| Langfuse sin configurar/desactivado | Sin cliente/exportador ni llamadas de red; agente y comandos de historial operan. | 5 |
| HTTP 401/429/500, red caída o lenta | Degradación y reintento acotados, sin espera en event loop o log de credenciales; historial intacto. | 5 |
| Saturación | Memoria/colas acotadas, contadores de omisión y ninguna presión trasladada al escritor crítico del historial. | 5 |
| Cierre, cancelación y SIGKILL | Drenar historial primero; flush con límite efectivo, recursos limpios; pérdida de spans marcada no verificada y sin promesa de replay durable. | 5 |
| Reintento del mismo lote | IDs preservados; comportamiento real de reingestión documentado, sin inflar invocaciones ni tokens. | 1, 4 |
| Aceptado vs ingerido | Consultar API/UI local con deadline acotado; recepción HTTP/force_flush por sí solos no completan aceptación. | 5, 6 |
| Reinicio de Langfuse | Traza sintética conservada y visible; bases/credenciales/puertos aislados. | 6 |
| Historial/purga | Consulta funciona con Langfuse detenido; purgar PG no afirma borrado Langfuse; procedimiento separado probado con fixtures. | 1, 5 |
| Regresión completa | Pruebas previas de CRM/historial y contratos de ocho tools/prompt conservados; sin claves, grabaciones o conversaciones reales en Git. | 1–6 |

## Evidencias que deben conservarse al implementar

- Versiones exactas de servidor, SDK, OTel y redactor/modelo, digest/referencia de Compose y límites efectivos.
- IDs de conversación/traza/items/calls ficticios, consultas PostgreSQL y comprobación API/UI Langfuse después de ingestión.
- Captura de payload de pruebas con señuelos que demuestre ocultación en todos los canales; fixture original ficticio y resultado esperado, sin datos de clientes.
- Resultados de fallos y teardown, tiempos medidos del cierre/exportador y contadores de pérdida. No atribuir al tracing la solución del bug de audio #1 sin prueba específica.
- Audio sintético real al modelo solo cuando se implemente y reporte su consumo; herramientas contra CRM simulado. No ejecutar POST/PATCH en Twenty real para probar Langfuse.

## Revisión del contrato

**Coherencia:** seis capacidades con intención y resultado observable; los tres
anexos distinguen captura durable, observabilidad best effort y proyección de
contenido. Los estados y pruebas no convierten una traza aceptada en completa.

**Conservación:** se mantienen spec antes de código, Docker local y contenido
con datos personales ocultos elegidos por el usuario, correlación de todos los
registros pertinentes, limitaciones Realtime y reglas CRM. Credenciales, destino
productivo y políticas no definidos no se presentan como aprobados. Backend de
redacción, timeouts y límites quedaron fijados y probados, sin fallback crudo.

Veredicto histórico previo a la revisión con el usuario: las pruebas cubrían
transporte, aislamiento y corpus de privacidad, pero resultaron insuficientes
para acreditar CAP-3 en Messages. La aceptación de contenido se reabre abajo. No certifica carga productiva, completitud acústica ni
anonimización universal; las omisiones conservadoras de contenido son visibles.

## Evidencias de la primera implementación · 30 de noviembre de 2026

| Verificación | Resultado observado |
|---|---|
| Regresión completa | `HISTORY_TEST_DATABASE_URL=<base aislada> uv run python -m unittest discover -s tests -v`: **127 pruebas**, sin skips, 13,238 s. Incluye CRM, journal/PG, startup/cancelación, entrypoint habilitado, contexto padre y reutilización desactivada. |
| Revisión | Tres revisiones independientes y feedback al implementador. Se corrigieron privacidad, identidad, captura, límites, batching y brechas de pruebas; ningún hallazgo de esta entrega queda diferido. |
| Payload completo | Span admitido y preservado; trace state, recursos, scopes, eventos, links y mensajes de error sin señuelos. Una mutación que conserva trace state hace fallar la prueba corregida. |
| Cierre real | Cola de 4.096 spans de 33k con HTTP lento: proceso sale en menos de 5 s y realiza una sola solicitud. Redactor real estancado: deadline, kill y recolección del PID comprobados. No hilo abandonado de force_flush. |
| Docker local | Seis servicios aislados, UI autenticada, health 4.90.0, ingestión API v2; traza conservada tras reiniciar. Borrado separado de una traza ficticia y ausencia posterior comprobados. |
| Audio online final | Dos entradas WAV ficticias, sin dispositivos; crear empresa/persona/oportunidad y añadir teléfono sobre el mismo ID. Historial `closed/synced`, cierre de observabilidad **1,026 s**. |
| API/PG desde nuevo proceso | **36 observaciones**, siete inferencias y cuatro tools nativas correlacionadas con cuatro copias de tipo SPAN; capture coincide con PG y raíz, sesiones distintas, señuelos personales ausentes. Diálogo copiado instantáneo y tools con tiempos observados. |
| Consumo Realtime | En la traza online final: 38.766 tokens de entrada y 1.349 de salida observados por SDK; modalidades/caché no se suman dos veces. TTFT de primer audio disponible; costos no soportados quedan nulos. No es un total facturado ni incluye otras ejecuciones de prueba. |
| Audio con destino caído | Mismo flujo con nuevo UUID y `127.0.0.1:9`; actualización correcta, historial `closed/synced`, degradación visible, cierre **0,725 s**. |
| Higiene | `compileall`, `git diff --check`, comparación de contratos y escaneo de archivos versionados contra credenciales locales correctos. |

Identidades finales ficticias:

- Online: `d0116056-7dd6-480c-9301-72c46bc94404`; traza `5ba126db7d15dcd9c84ef70d78c607bb`.
- Offline: `e799c4db-b039-419b-a29a-12aba7aa7002`; no se afirma ingestión.
- Reportes locales ignorados: `verificaciones/langfuse-audio-final-online.json`,
  `langfuse-audio-final-offline.json` y `langfuse-validacion-final.json`.

El filtro oculta el campo completo ante señales de contacto/incertidumbre. En
el audio final varios turnos quedaron omitidos y `content=partial`; se conservan
los roles, estados, IDs, acciones y el texto que superó el filtro. La revisión
del operador debe tener en cuenta ese límite. No se ha probado una llamada SIP,
una sala real con reporte JobContext, una conversación humana ni carga productiva.
El bug de consola #1 continúa separado; no se acredita resuelto por estas pruebas.

## Evidencia de reingestión · implementación del 30 de noviembre de 2026

Con Langfuse 4.90.0 se reenviaron deliberadamente los mismos dos spans ficticios,
conservando sus IDs y sin llamadas OpenAI ni CRM. La lectura API v2 inicial mostró
cuatro filas para dos IDs; el uso canónico por fila era correcto, pero sumarlas en
ese instante duplicaba el consumo del lote. La consulta posterior de solo lectura,
70,455 segundos después del inicio del fixture, devolvió dos filas y dos IDs
únicos. Este montaje mostró deduplicación eventual; no se midió un plazo máximo
ni se acredita una garantía inmediata o exactamente una vez.

Evidencia local ignorada: `verificaciones/langfuse-api-independiente.json` conserva
el estado inicial y `verificaciones/langfuse-reingestion-eventual.json` la consulta
posterior. No contienen diálogo humano. El transporte de Anita conserva un único
intento, sin replay automático, backfill u outbox adicional. Los IDs deterministas
son referencias de correlación, no una garantía de idempotencia del servidor.
Los contadores obtenidos durante la ingestión asíncrona deben interpretarse con
esta limitación; no representan una factura de OpenAI.

## Corrección de contenido e Inputs · aceptación independiente

La observación del usuario reveló dos fallos: Messages vacío pese a spans
aceptados y ocultación de mensajes completos por reglas demasiado amplias.
El 30 de noviembre se contrastaron dos fixtures ficticios en la UI 4.90.0:

- Chat completo solo en AGENT raíz: Preview legible, Messages sin mensajes.
- Mensajes estructurados en GENERATION y TOOL con call ID común: Messages
  presenta user, assistant y herramienta expandible con Input/Output correctos.

Estas pruebas de formato no son inferencias reales ni aceptación del runtime.
El cierre exige ahora audio Realtime sintético con CRM en memoria, lectura
API/PG, prueba visual de Messages de esa nueva traza, argumentos/resultados
y entradas/salidas de las inferencias reales, ausencia de duplicados y
regresión completa. Las identidades personales se ocultan por segmento; no
se acepta como éxito un saludo o una consulta normal totalmente omitidos.

### Resultado final de la corrección

El subagente implementó y recibió feedback; el agente principal revisó fuente,
contratos, pruebas y UI por separado. Se corrigieron ocultación excesiva, mapping
de Messages, duplicación de tipos por metadatos de setup y espejo del chat en
Input/Output de la raíz. El alcance local de CAP-3 queda aceptado con los límites
de captura ya documentados.

| Comprobación | Evidencia final |
|---|---|
| Suite completa | **139 pruebas**, sin skips, 15,761 s, PostgreSQL exclusivo de pruebas. Incluye fallo y timeout reales del subproceso redactor; gen/tool diferidas conservan IDs/padre/tiempos/estado/consumo una vez y exportan sin IO ni PII ante ese fallo. |
| Audio Realtime nuevo | Dos WAV ficticios, salida silenciosa, CRM en memoria. Crear empresa/persona/oportunidad y añadir teléfono al mismo contacto. Historial closed/synced; cierre de observabilidad **1,513 s**. |
| Correlación/entrega | **30 observaciones**, **6 GENERATION reales**, **4 TOOL**; mismos call IDs en historial, IO y ejecución. 30 aceptadas por HTTP, cero fallidas/suprimidas/no verificadas; cero huérfanos o descartes. |
| IO y uso | Seis inferencias con Input/Output y procedencia explícita; llamadas en assistant.tool_calls asociadas al resultado. 32.643 tokens de entrada y 1.101 de salida observados, sin sumar dos veces modalidades ni setup. No equivalen a facturación. |
| Utilidad/privacidad | Content=redacted, cero campos totalmente omitidos en esta traza. Saludo, consulta de 450 gallinas, negativa de contacto, títulos y detalle técnico legibles; nombre/finca/teléfono ocultos. Null/vacíos y tipos conservados. Corpus negativo y protobuf completo verificados. |
| UI real | Messages muestra ambos lados, cuatro herramientas expandibles con Input/Output. Preview de realtime_inference permite revisar el contexto observado y la respuesta/llamada. Comprobación visual independiente, no inferida de HTTP200. |
| Raíz de respaldo | Fixture sin OpenAI/CRM: Input de metadata fija y Output con un único snapshot de diálogo. Preview comprobado sin duplicación. No se usa para simular GENERATION ni se afirma que alimente Messages. |
| Contratos/higiene | Prompt, voz/modelo, ocho schemas, servicios/reglas CRM, dependencias y comando sin cambios. Diff check, compilación y escaneo de 67 archivos contra credenciales locales correctos. |

Identidades y evidencia local ignorada:

- Audio aceptado: conversación `3b32f61d-7b5b-4c73-97ac-42781d41d6bd`,
  traza `ac7bae56e162187643630ef0a4ad4774`.
- Fixture raíz posterior: traza `919b53306a2ea4073f1e2180fd6385ca`, sin modelo/CRM.
- `verificaciones/langfuse-correccion-io-final.json`: checks, API/PG y CRM ficticios.
- `verificaciones/langfuse-correccion-final-ui.png`: Messages con Input/Output
  de crear_empresa y respuesta de Anita; capturas adicionales del diálogo/tool.

El Input de la generación es contexto **observado**, no el request exacto ni el
contexto interno del servidor Realtime. El harness conserva capture=partial por
reporte JobContext ausente y límites de observación ASR del SDK; no acredita
completitud acústica. Export=unverified en el registro automático significa que
el runtime no consulta la UI: aquí la ingestión y representación se comprobaron
independientemente. No se inició micrófono ni se escribió en Twenty real. Las
trazas humanas anteriores no se reexportaron; conservarán el formato anterior.
