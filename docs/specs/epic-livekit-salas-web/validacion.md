# Plan de validación independiente

Contrato: [R1…R10](epic-livekit-salas-web.md). **Todas las pruebas de esta nueva
entrega están pendientes.** Las 179 pruebas de la base son antecedente de
consola/audio, no una validación de Server, navegador o Egress.

## Método y puertas

1. Usuario revisa y aprueba la spec. Hasta entonces solo documentación y rama;
   no levantar servicios ni iniciar un implementador por escribir estos archivos.
2. Subagente GPT-6.1 Sol implementa primero un spike aislado: versiones/digests,
   Docker/ICE Mac, starter propio sin Cloud, transcripción y Egress estéreo.
3. Principal inspecciona diff y repite comprobaciones con fixtures propios. Cada
   hallazgo vuelve al implementador; ningún resumen del subagente basta.
4. Extender al flujo durable, fallos, privacidad, compatibilidad y purga. Probar
   con PostgreSQL/buckets/puertos exclusivos, sin tocar clientes Twenty reales.
5. Principal verifica API, señales de audio y UI final; conserva evidencia
   técnica saneada y datos de prueba privados ignorados.
6. Solo después pedir llamada humana de aceptación. Micrófono/navegador no se
   activan por editar archivos o arrancar infraestructura. No dar aceptación por
   hecha con una prueba sintética o reproducción silenciada.

## Matriz de aceptación

| ID / requisito | Escenario y resultado verificable |
| --- | --- |
| V-01 / R1,R8 | Inventario antes/después y arranque aditivo. Historial/objetos previos intactos, Langfuse en3000 y UI propia sin colisión; Redis nuevo separado. Reinicio conserva control y pendientes. |
| V-02 / R1,R2 | Browser host y Egress Docker conectan a LiveKit autoalojado en el Mac; paquetes de audio reales en ambos sentidos. Fijar digest/arquitectura y rutas ICE, no aceptar solo healthchecks verdes. |
| V-03 / R2,R9 | Build reproducible desde starter SHA/lock. Config ausente falla cerrado; captura de requests no contiene homepage-agent, Cloud token server, fuentes remotas en build ni credenciales de servidor en bundle. |
| V-04 / R2,R8 | Realtime con audio ficticio: usuario/Anita atribuidos, segmentos finales y respuesta interrumpida coherentes; sin segunda ASR. Historial desde otro proceso y Messages con diálogo/IO correlacionados. |
| V-05 / R3 | Doble clic, retry de crear/token y reconexión: una llamada/sala/job/CID/root/grabación por intención. Timeout/crash después de aceptar CreateRoom o Dispatch pero antes de ack local adopta el efecto existente sin repetirlo; un job sin claim válido no abre Realtime ni historial. Cambiar IDs del request no permite elegir otra sala o CID. |
| V-06 / R4 | Colgar repetido y durante voz/CRM: micrófono local parado ≤2s incluso con backend inaccesible/lento y job/sala cerrados ≤30s en fixture sano; tool en vuelo conserva resultado observado/incierto, sin repetición comercial. AgentServer y Server conservan PID/uptime. |
| V-07 / R3,R4 | Segunda llamada tras colgar tiene nuevos IDs y funciona sin Ctrl+C/restart. Dos salas ficticias simultáneas: cerrar A no corta B; PCM, transcripción, root y tools no se cruzan. No extrapolar concurrencia productiva. |
| V-08 / R4,R7 | Cerrar pestaña, pérdida abrupta y red transitoria: mismo CID durante reconexión, límite de ausencia45s con reconciliación, ninguna sala/job/Egress huérfano permanente. No depender de beacon/heartbeat de pestaña. |
| V-09 / R5 | Inicio con micrófono silencioso/muteado: conectar participantes sin habla previa, Egressready y saludo completo. Fixture conocido incluye solapamiento, silencio, interrupción y republicación; comparar señal/correlación por canal y roles0/1. |
| V-10 / R5 | COMPLETE,FAILED,ABORTED,LIMIT_REACHED, archivo ausente/truncado/unilateral: estados veraces, nunca finalized por defecto. Validar originalOGG y derivadoWAV16k por separado y conservar proveniencia. |
| V-11 / R5,R7 | Cotas de duración/bytes/spool/memoria y normalizador atascado o archivo malicioso: procesos terminados/recogidos, tareas fallidas visibles; no llenar disco ni perder pendientes para admitir otra llamada. |
| V-12 / R6,R10 | Fixture≤90s con todos los servicios sanos: desde Colgar hasta audio verified≤120s, sin CLI ni intervención. API v2 confirma root/CID, tipoSPAN, attachment/hash y cero generaciones/tools/tokens extra. UI reproduce el archivo completo. |
| V-13 / R6,R7 | StopEgress aceptado pero archivo aún no final: no publicar prematuramente. Root todavía no ingerido permanece pendiente; root borrado/tombstone no se recrea. |
| V-14 / R7 | Webhook perdido/duplicado/desordenado, evento tras reinicio, ListEgress sin histórico antiguo: estado durable y reconciliador convergen. 2xx solo después de persistir actualización/tarea. |
| V-15 / R7 | Timeout de CreateRoom/Dispatch/StartEgress después de aceptar, crash antes de guardar ID y múltiples coincidencias: no repetir a ciegas; adoptar solo una identidad verificable o marcar unknown/limpiar. Claim vencido sin muerte de job comprobada no abre un segundo agente. |
| V-16 / R7 | Caída/reinicio backend, job, publicador, Egress, PG, SeaweedFS y Langfuse en etapas distintas: leases vencen, publicación se retoma sola al recuperar destino dentro de política; no vuelve a llamar modelos ni CRM por un retry de audio. Con S3 caído al cerrar, backupEgress persistente conserva el original tras recrear contenedor y el recuperador lo copia/verifica automáticamente. Si tampoco hay backup válido, estado missing/partial, nunca éxito. |
| V-17 / R9 | Sesión/Origin/CSRF/JWT ajenos y permisos de video/admin: rechazo. JWT viejo después de cerrar no recrea sala, dispatch o grabación; frontend no reutiliza token cacheado. API estado sin PII/URLs. |
| V-18 / R8,R9 | Señuelos en eventoEgressInfo/requestS3/error/transcripción/tools: secretos no llegan a logs/DB/trazas. UI propia puede mostrar transcripción en vivo; Langfuse la conserva redactada. No registrar body de webhook ni EgressInfo entero. |
| V-19 / R8,R9 | Cancelar/purgar mientras se graba/normaliza/sube, restart después: no resurrección; originalOGG/derivado/backupEgress/temporales retirados según política. Un medio compartido y grabaciones v1 ajenas permanecen; purga conserva la excepción SQL limitada actual. |
| V-20 / R8,R10 | Regresión completa sin skips con PG aislado y flujo comercial sintético de alta+actualización, lectura de manifiestosv1, CLI/manuales. Llamada humana posterior comprueba escucha, botónColgar, audio automático y segunda llamada. |

Los presupuestos de2/30/45/120s son propuestas de laboratorio de A3, no resultados
medidos. Registrar reloj de origen, condiciones y duración de cada fixture. Si
un límite no es viable, documentar causa y acordar cambio antes de declarar pase;
no reducir cobertura o umbrales para ocultar silencios o pérdida del saludo.

## Revisión documental de la propuesta

El 1 de diciembre de 2026 se contrastaron el alcance original, la base de código,
el MCP LiveKit y las fuentes oficiales. La revisión del principal y dos subagentes
de investigación incorporó control de arranques inciertos, parada inmediata del
micrófono y recuperación del backup Egress. Se comprobaron enlaces locales,
frontmatter, diez IDs de requisito y su cobertura en los veinte escenarios.
Esta revisión no acredita ejecución de esos escenarios ni aprobación del usuario.

## Evidencia mínima y cierre

Informe por llamada ficticia: call_id, room/job/CID/trace/egress/recording IDs,
versiones/digests, tiempos, transición de estados, hashes por archivo, formato,
roles/señal/correlación, conteos de inferencias/tools/tokens y resultado API/UI.
No incluir JWT, claves, URLs firmadas, diálogos ni audio humano en GitHub.

Reportes/capturas/audio van a rutas privadas ignoradas; versionar solo resumen
saneado. Diferenciar decodificación, reproducción silenciada, escucha humana y
captura acústica. Manual de operación debe identificar cómo consultar pendientes,
agotados, faltas de traza/captura, cancelación, purga y rollback.

El caso normal se acepta solo sin reparar archivo, ejecutar publicador manual,
reiniciar servicios o modificar trazas a mano. Recuperación de fallos se acredita
por separado. No cerrar aceptación hasta revisar la evidencia del principal y
la prueba humana que corresponda, ni presentar esta spec como código funcionando.

