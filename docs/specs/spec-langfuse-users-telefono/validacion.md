# Validación propuesta

Ninguna comprobación de esta lista representa implementación ya ejecutada.
La inspección de la regla propia del VPS fue solo lectura y confirmó hide=true.

| ID | Comprobación | Resultado esperado |
|---|---|---|
| U1 | Origen SIP válido, destino distinto, llamadas del mismo origen y de otro | Mismo userId para mismo número, distinto para otro; UUID por llamada diferente |
| U2 | Sin origen, anonymous/private/restricted, local sin país, URI/extensión/oversize/inyección | Sin usuario, diagnóstico sin PII y atención sin pregunta para tracking |
| U3 | Normalización internacional y separadores permitidos | Representaciones inequívocas convergen; no inferir país |
| U4 | SIP/room/trunk/rule/dispatch no autorizados, web/consola/job.metadata falsos | No asignar usuario por esos datos ni cambiar autorización |
| U5 | Root/nativos/proyección/TTS/tools/audio con dos CIDs simultáneos | UserId idéntico dentro de cada CID y ausencia de contaminación entre CIDs |
| U6 | Intento de user.id inyectado en span y PII en canales alternos | Filtro final usa identidad autorizada por CID; PII solo en userId |
| U7 | Envío OTLP real a Langfuse4.90.0 + API/UI | Users muestra agrupación, generaciones/costo/tokens/latencias y traza correcta; sin doble conteo |
| U8 | Audio automático al colgar, reinicio publicador/reintento y raíz legacy | Audio conserva userId de raíz y mismos IDs/hash/padre; legacy sin usuario; no copia privada adicional |
| U9 | Error/timeout Langfuse/redactor, cierre/cancelación, tombstones/purga simulada | Atención y estados existentes conservados; no recuperación manual ni resurrección de datos |
| U10 | Logs/repr/counts/diagnostic/journal/historial/manifiestos/HTTP baggage/archivos Git | Ningún teléfono de tracking fuera del único campo OTLP autorizado; logs internos LiveKit se evalúan aparte según frontera documentada |
| U11 | Flagfalse/default, reapply, activación/rollback con gate e idle | Código anterior compatible; opción hide/flag coherentes, regla y otros servicios preservados, secretos0600 |
| U12 | Dos llamadas humanas PSTN futuras desde el mismo número, tras activación | UserId coincide con número de red sin dictarlo, dos sesiones y audio automático bajo el mismo usuario |

## Ejecución prevista

Sol implementa; principal revisa y prueba con feedback. Unit tests nuevos para
normalización, propagación/exportación, media y operación; regresión completa
con PostgreSQL exclusivo y Docker cuando corresponda, sin omitir checks requeridos.
`uv lock --check`, sync frozen/import como servicio, compileall y diff-check.
No instalar otra librería telefónica ni actualizar el stack por este cambio.

Las pruebas automáticas usan teléfonos ficticios, audio sintético, CRM en memoria,
cuentas existentes y Langfuse de pruebas autenticado. Verificar Users por API/UI,
observaciones de raíz/inferencia/tool/audio y payload OTLP completo. Consulta
real independiente: mismo usuario con dos trazas/sesiones distintas; otra identidad
separada. Reiniciar solo el publicador de fixture para demostrar recuperación de
userId desde raíz. No registrar números reales en artefactos versionados.

Activación VPS después de pruebas: inventario y snapshots privados, gate/idle,
instalación selectiva, regla propia y flag coherentes, readiness y rollback.
Comparar IDs/tiempos de servicios. No modificar Twilio, DNS, SIP/Server/Egress,
Traefik ni almacenes para introducir user tracking. Solo agente/publicador se
recargan. Conservar toda grabación/historial previo.

U12 queda como aceptación humana posterior explícita. No sustituirlo por una
fixture ni prometer fidelidad de caller ID o acceso a números ocultos. No iniciar
hardware, pedir teléfono por voz, probar carga ni crear registros Twenty.
