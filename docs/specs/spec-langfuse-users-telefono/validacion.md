# Validación

La tabla conserva los criterios aprobados. La ejecución y sus resultados están
documentados debajo; la inspección inicial había confirmado hide=true.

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

U12 exige aceptación humana explícita, realizada después de activar, según el
resultado siguiente. No prometer autenticidad del caller ID ni acceso a números
ocultos. No se inició hardware local ni se escribieron registros Twenty en las
pruebas automáticas.

## Resultado independiente · 3 de diciembre de 2026

- 317/317 tests correctos, sin skips, PostgreSQL exclusivo y Docker; lock check,
  sync frozen/inexact, compileall, diff y escaneo de claves correctos. Incluye
  normalización, orígenes rechazados, web/consola/flagfalse, aislamiento, spoofing,
  payload completo, audio/reintentos/legacy/purga simulada y operación con fallos.
- Ingesta real4.90 con cuatro tareas superpuestas: mismo teléfono ficticio en dos
  UUID, otro separado y ausencia sin usuario. Todas las observaciones conservaron
  su asociación; sin número en metadata, IO o diagnósticos.
- Dos llamadas SIP ficticias completas con Realtime/Eleven/Egress reales y CRM en
  memoria: cuatro turnos, tres tools, cinco generaciones y 43 observaciones por
  llamada. Ambos audios finalized/verified, descarga/hash comprobados y cierre
  persistido. Reinicio del publicador antes de primera entrega, sin publicación
  manual. Dos grabaciones legacy sin userId siguen verificándose.
- Users comprobado en UI con diálogo, tools, TTS y audio bajo el mismo usuario.
  Tokens verificados sin duplicación, incluida partición input/caché. El modelo
  no tiene precio configurado en el Langfuse local: el campo de costo existe,
  pero no acredita costo real facturado por el proveedor.
- Se corrigieron cuatro hallazgos: espejo automático de user.id en metadata,
  ausencia representada como string vacío, firma real del SDK al actualizar regla
  y gate retenido ante snapshot inválido previo a mutación. La revisión quick y
  sus decisiones figuran en el plan; sin hallazgos diferidos de este cambio.
- VPS: 13 archivos revisados instalados con snapshot bajo mantenimiento/idle.
  Activación, reapply del endpoint, rollback de código y configuración y
  reactivación comprobaron worker/health/control/proxy, permisos como servicio y
  coherencia regla/flag. SIP, contenedores de transporte/almacenes y credenciales
  de aplicación preservados; gate retirado.
- **U12 humano correcto:** el usuario completó dos llamadas desde el mismo
  teléfono. API del VPS confirmó un único userId, dos UUID, 3 y 9 turnos, 32 y 62
  observaciones con usuario correcto; ambas closed/synced, sip_bye y audio
  finalized/verified automático. No hubo tools en estas dos llamadas humanas.
  Teléfono, diálogo y audio humanos no se incorporaron a Git.
- Escaneo privado de journal del agente desde la activación: número de origen
  ausente en logs de aplicación. El reporte conserva solo comprobaciones booleanas;
  los logs internos del transporte mantienen la frontera documentada.

Evidencia privada ignorada: `verificaciones/langfuse-users-principal/` contiene
`suite-reviewed.log`, `ingestion_probe.json`, `sip-proof.json`, `metrics.json`,
`legacy-audio.json`, `users-ui.png`, `vps-rollout.json` y `pstn-acceptance.json`.
La captura es de datos ficticios; los reportes humanos excluyen el teléfono y el
contenido. Todos los procesos y contenedores de fixture terminaron; el piloto
del VPS continúa atendiendo con tracking habilitado.
