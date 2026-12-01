# Validación y secuencia de implementación

Esta fase valida el contrato y su evidencia documental. Ninguna prueba de Langfuse,
redactor o Docker descrita aquí se considera ejecutada por haber creado esta spec.
Las 95 pruebas del historial y la conversación humana previa son línea base, no
validación de la integración nueva.

## Orden de trabajo posterior

1. **Spike de compatibilidad y privacidad sin datos reales.** Fijar servidor/SDK/OTel y redactor local. Con exportador en memoria/HTTP de captura, comprobar spans nativos con `record=False`, root/contexto por job, filtro de PII y formato de proyección propia. Verificar su UI después del montaje local. Medir timeouts/reintentos efectivos. Si falla una propiedad central, actualizar la spec antes de seguir.
2. **Montaje local aislado.** Derivar Compose de la referencia documentada, fijar imágenes, revisar recursos y bindings, generar secretos locales y crear proyecto/key pair. Verificar UI/ingesta autenticadas y volumen tras reinicio. Sin tocar las bases de historial o Twenty.
3. **Runtime y proyección modular.** Proveedor/cliente por proceso, contexto por conversación, observer CRM opcional, redacción y colas separadas. Preservar schemas, prompt y reglas de negocio.
4. **Referencias y operación.** Metadata del historial y consulta CLI, diagnósticos de exportación/contenido, configuración y ejemplos; documentar retención y eliminación separadas.
5. **Verificación independiente.** Regresión de historial/CRM, dos sesiones, fallos, audio sintético Realtime con CRM simulado y lectura desde nuevo proceso. Una conversación humana solo si el usuario vuelve a solicitarla.

No desplegar ni abrir micrófono por aprobar únicamente la spec. La implementación
requiere la instrucción posterior de desarrollar, igual que en la fase de historial.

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
redacción y timeouts quedan sujetos a spike obligatorio, sin fallback crudo.

Veredicto: propuesta coherente y lista para revisión. No certifica implementación,
compatibilidad de dependencias, ocultación real de PII o carga productiva.
