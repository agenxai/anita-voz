# Validación del laboratorio de salas

Implementación del 1 de diciembre de 2026; las ejecuciones finales cruzan a
2 de diciembre UTC. Evidencia completa privada e ignorada en `verificaciones/`
y `livekit-infra/spike/`. Las pruebas automáticas descritas no usaron
micrófono/bocinas humanos ni Twenty real. OpenAI Realtime/ASR sí fue real; el CRM
de las llamadas ficticias vive en memoria dentro de cada job **PROCESS**. La
prueba humana posterior se registra al final; no es aceptación productiva.

**Real** identifica efectos sobre el montaje local; **simulado** identifica
adaptadores/tiempo de prueba. **Parcial** conserva casos no ejecutados de un V
compuesto; no equivale a fallo del caso normal. La spec de validación original
permanece como contrato, sin reemplazar sus escenarios por los tests.

| ID | Resultado y evidencia ejecutada | Límites pendientes |
| --- | --- | --- |
| V-01 | Real: arranque aditivo, puertos3004/3005;78 objetos anteriores conservan hash/metadata/tags. `salas-conservacion.json`, contraste principal `salas-backup-conservacion-principal.json`. Reinicio de servicios con volumen conservado. | Sin evaluación productiva. |
| V-02 | Real: navegador host↔Server y Egress Docker; spike primario descargado4.241125s/16k/2ch, tonos440/880 separados1720x/2133x. `salas-spike-principal-s3.json`. | ICE acreditado solo en este Mac/arm64. |
| V-03 | Starter oficial SHA/licencia/lock; Node24/pnpm9.15.9, install/build/lint/tests. Browser final sin requests externos ni fallbackCloud. | No matriz multiplataforma. |
| V-04 | Real: streams nativos de ambos roles, historial nuevo proceso; comercial PROCESS con tres altas y `actualizar_persona`,4 TOOL/inputs/outputs y Messages API/UI comprobados por principal. `salas-e2e-process-tools.log`, capturas `salas-messages-principal.png`, `salas-tool-ui-principal.png`. | Interrupción forzada de una respuesta en sala nueva no ejecutada; regresión previa de historial sí la cubre. |
| V-05 | PostgreSQL real: intención idempotente/claim único/autorización. CreateRoom y Dispatch aceptados con respuesta perdida, reinicio de servicio y adopción sin repetir, efectos simulados en `test_rooms_startup.py`. | Timeout post-accept de red LiveKit real no inyectado. |
| V-06 | Real browser: dos /end abortados; tracks ended0.5/0.6ms y cierre1.094/1.070s. PID AgentServer60268 y uptimeServer conservados. `salas-browser-2026-12-02T02-22-38.555Z-abort-end.json`, contraste `salas-dos-llamadas-principal.json`. Test de publicadorA bloqueado no impide cerrarB. | Colgar exactamente dentro de PATCH CRM no forzado en nueva sala; incertidumbre de tools cubierta por regresión. |
| V-07 | Real: dos llamadas consecutivas y dos salas PROCESS simultáneas. A cerró32s antes queB, que siguió audio/texto; IDs y tool_call_ids disjuntos. Marcadores1400/2100Hz exclusivos separados134x/132x. Ambas verified12.04/13.07s. `salas-concurrencia.json`. | No acredita carga ni más de dos salas. |
| V-08 | Real: pausa exclusiva Server12.061s+cierreWS, RTP712 fijo e ICEdisconnected durante corte; media/señal vuelven1.004s, UIReconectando, CID/job/root/observación/RID/Egress/ownerPID/PIDAgentServer/uptimeServer intactos. Colgar mic3.3ms/cierre1.065s/audioverified11.156s. `salas-browser-2026-12-02T02-59-05.181Z-reconnect.json`, contraste `salas-reconexion-principal.json` API/hash. Sala asignada ausente cierra con room_missing y sigue pollingEgress, probado con PG/transport. | El corte afecta Server y ambos extremos RTC/Egress, no solo red del navegador. Pestaña abrupta se complementa con /end perdido y supervisor, sin afirmar que se inyectó cada tipo de red. |
| V-09 | Real: micrófono ficticio silencioso antes de EgressACTIVE, saludo/input readiness antes de Puede hablar; grabación comercial saludo correlación0.989 y frases0.882/0.932, roles comprobados. `salas-process-senales.json`. Fixture Egress real adicional22/22: solapamiento, silencio, corte y republicación con SIDnuevo/mismaidentidad; correlación0.9788/0.9786 y señal posterior completa. `salas-senales-republicacion.json`, contraste independiente `salas-senales-principal.json`. | Sin cobertura acústica humana. |
| V-10 | Real: OGG primario/backup y WAV validados; jobcrash unilateral `partial`, OGG inválido rechazado por ffprobe Docker0.323s sin WAV. Terminal COMPLETE/lateACTIVE y múltiples productores simulados con PG. | FAILED/ABORTED/LIMIT_REACHED reales no provocados; estados/ausencia/truncado cubiertos por tests. |
| V-11 | Real: decoder512MiB/swap/32PIDs/networknone/readonly; SIGKILL padre+CLI deja huérfano que arranque retira, inválido sin contenedor residual. `salas-decoder-sigkill.json`, `salas-decoder-invalido-principal.json`. PG: cuota/reserva rechaza antes de efectos y conserva pendientes;5 intentos no respawn. | No llenar físicamente el disco ni ejecutar llamada30min; límites ejercidos con fixtures/fakes. |
| V-12 | Real: browser normal audioverified11.13s; comercial PROCESS82.32s entrega12.04s sin reparación/CLI; API confirma hash/root/parent/SPAN sin generaciones/tools extra y UI reproductor en misma traza. | Reproducción silenciada y señales; escucha humana pendiente. |
| V-13 | PG/simulados: terminal obligatorio, root pendiente sin intentos upload; tombstone precede entrega. Real jobSIGKILL conserva original+WAV y no fabrica padre ausente. `salas-job-sigkill.json`. | Deadline10min acelerado solo mediante timestamp del fixture cerrado; está identificado como reloj simulado. |
| V-14 | PG real: webhook firmado sin campo room, EgressInfo con señuelo no persiste; terminal y tarea en transacción, ACTIVE tardío no revierte terminal. Polling y antiguo ausente de ListEgress probados con adaptador simulado. | No pérdida/desorden de paquetes webhook en red real. |
| V-15 | PG real/efectos simulados: timeout post-accept de CreateRoom/Dispatch/StartEgress, restart/adopción, coincidencias múltiples y cancelación entre intent/start. Lease vencido no permite segundo claim. | No proxy de red post-accept real. |
| V-16 | Real: destino S3 inválido solo para requestfixture→backupCOMPLETE privado; recrear Egress y worker adopta/copia/verifica automáticamente. `salas-backup-reinicio.json`. JobSIGKILL→historialabandoned, original/WAVpartial, parent exacto ausente→missing_trace, cero uploads/model/CRM repetidos. Backend/publicador+testPG+Langfuseweb reiniciados con tarea pendiente; `salas-reinicio-destinos.json`. | Fallo endpointfixture no es caída global Seaweed. Backend/LF/PG reinicio controlado y proceso jobSIGKILL; no todas las combinaciones de etapa/caída. |
| V-17 | Real Server principal: JWT scopedmicrophone, DeleteRoom y mismo JWT aún vigente rechazado404 sin autocreate. `salas-jwt-principal.json`. Autenticación/origin/CSRF/owner y API real compilada en7tests web. | No servicio público. |
| V-18 | PG/web: señuelo firmado EgressInfo no se persiste; payload/logging crudo desactivados en nuevosServer/Egress. Langfuse comercial con inputs/outputs redactados comprobados API/UI. CredencialesEgress→bucketLangfuse403 y anónimoEgress403. | No garantía universal de anonimización de texto; audio privado conserva voz. |
| V-19 | Real: purga v2 durante tonos activos en dos salas propias: objeto primario y backup nativo16014B+EG.json retirados tras terminal; tombstone, temporales administrados canarios y freshPublisher sin resurrección.22 objetos previos y dos manifiestos v1 con asociaciones compartidas reales (other_refs2) intactos, API/hash/catálogo verificados. `salas-purga-v2-real.json`, contraste `salas-purga-principal.json`, script `probar_salas_purga.py`. Carreras purge/start y upload con PG/fakes complementan. | Temporales locales fueron canarios administrados; los originales primario/backup y destinos sí fueron reales. No se purgaron referencias compartidas ajenas. |
| V-20 | Suite completa con PG aislado sin skips, manifiestosv1/CLI preservados, comercial PROCESS con alta+actualización real del modelo y CRM memoria. Manual de operación/rollback y envexample sin secretos. Prueba humana del flujo normal confirmada el 2 de diciembre; estados técnicos contrastados abajo. | Falta confirmación explícita de escucha de ambos lados de la grabación. Sin aceptación productiva. |

La publicación conserva una identidad lógica por grabación. APIv2 puede mostrar
versiones físicas duplicadas transitorias del mismo observation_id; el contraste
de reconexión observó2versiones con igualID/padre/tipoSPAN. No se promete
exactamente una vez.

Intentos tempranos fallidos se conservaron: Egress COMPLETE con backup al agotarse
volúmenes Seaweed, cotas rlimit no compatibles en macOS, input abierto antes del
saludo y espera fija que cortaba teléfono durante tools, browser503 por starvation
del pool de locks. En reconexión, CDP no interrumpióUDP y un helper necesitó
convertir UUID a str; la pausa real reveló la etiqueta SignalReconnecting omitida
en UI, corregida y repetida con nuevo build. Se corrigieron y repitieron con nuevos IDs. Ningún archivo
reparado o publicación manual cuenta como caso normal.

El reinicio de job no crea una raíz que nunca terminó de exportarse. La custodia
valida y normaliza antes del gate de historial/root; `missing_trace` conserva el
original y derivado. Un retry explícito puede comprobar un padre ingerido tarde;
con tombstone/cancelación o lease activo se rechaza. Nunca reinfiere ni ejecuta CRM.

## Revisión final y regresiones añadidas

La revisión independiente adicional encontró tres defectos y el implementador
los corrigió: un job sin claim podía cerrar al dueño; el cierre previo al intento
de Egress conservaba una reserva pendiente; un fallo SQL posterior a publicar
podía sobrescribir el manifiesto con una copia anterior. La segunda inspección
confirmó las tres correcciones. Cinco tests nuevos cubren duplicado/sala ajena,
cierre sin intento con liberación de reserva, inicio incierto separado y los dos
fallos SQL posteriores al Processor. Los últimos usan efectos SQL/medios
simulados y archivos/Processor reales; no acreditan una caída física de PG.

El principal ejecutó **218 tests Python, sin skips, en27.165s** y **7 tests web,
sin skips, en3.486s**. Install frozen, build, lint, lock y compileall correctos.
Evidencia privada: `salas-suite-principal-post-review.log`. Al cerrar esa revisión
la aceptación humana seguía pendiente; esos resultados no la sustituyen.

Último E2E posterior a los parches: Realtime/RoomIO y destinos reales, CRM en
memoria, historial exclusivo de pruebas. Audio52.4605s, cuatro turnos y tres
tools; closed/synced y entrega verificada en14.075s. Principal contrastó formato,
hashes original/WAV, media_id y mismo parentSPAN por API. No publicación manual
ni reparación. Spike de transporte repetido correctamente; procesos de fixture
terminados. Evidencia privada `salas-principal-post-review.json`.

## Prueba humana del 2 de diciembre de 2026

El usuario confirmó que realizó una llamada completa y que, al colgar, todo
apareció en Langfuse. El principal consultó únicamente los IDs y estados técnicos
de la última llamada de desarrollo: `state=closed`, `capture=finalized`,
`delivery=verified`, sin causa de fallo. El manifiesto coincide con la conversación
y traza del control; duración 125.920375 s, entrega en un intento y sin error.
No se ejecutó publicación manual, reparación ni reinicio de servicios en esta
verificación. Evidencia privada sin diálogo ni argumentos:
`verificaciones/salas-humana-20261202.json`.

Esto confirma el recorrido humano normal de conversación, colgado y publicación
automática observado por el usuario, junto con los estados técnicos del sistema.
No se ha registrado una confirmación explícita de escucha de ambos canales del
adjunto. Tampoco explica ni reclasifica una grabación anterior marcada parcial;
esta llamada nueva sí tiene captura finalizada. Los límites de la matriz y la
telefonía pendiente se conservan. Los servicios siguen disponibles para el usuario.
