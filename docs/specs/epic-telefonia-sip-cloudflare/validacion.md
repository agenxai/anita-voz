# Validación requerida — SIP

Estado: piloto implementado y validado con dos llamadas PSTN humanas consecutivas.
El principal ejecutó un fixture
SIP real aislado el2dediciembre: INVITE/Digest, RTP bidireccional y BYE
confirmado, control cerrado con causa sip_bye, historial cerrado (7turnos,
3tools), captura finalized y entrega verified. Esto acredita ese recorrido local,
no toda la matriz. La comprobación independiente de API/hash/canales e IO pasó. La prueba de
dos SIP+web simultáneas y JWT web anterior también pasó. El stack VPS ya está
desplegado; TLS/SRTP, renovación staging con llamada activa y backup real pasaron.
El número está asociado al Secure trunk nuevo; ambas llamadas PSTN humanas
consecutivas fueron confirmadas y verificadas.
El subagente implementa; el principal inspecciona y ejecuta pruebas independientes.
Cada evidencia distingue transporte real, adaptadores simulados y pruebas pendientes.

| ID | Escenario y prueba exigida |
|---|---|
| V1 | Spike con imagen/digest SIP fijados en Mac/Docker: creación/listado/eliminación de trunk/regla mediante SDK instalado, autenticación y correlación exacta del participante/job, RTP/SDP alcanzables e INVITE/audio/BYE reales; sin PSTN ni micrófono. |
| V2 | Credenciales incorrectas, trunk/regla no permitidos, metadata web suplantada o participante no SIP: rechazo antes de OpenAI/historial/CRM, sin cerrar una sala legítima. |
| V3 | Mismo transporte/job duplicado y dos adopciones concurrentes: una llamada, reserva, claim, conversación, recording_id y raíz; reinicio conserva la asociación. |
| V4 | Cuota agotada, dos participantes candidatos o identidad ausente: error acotado y recursos propios liberados, sin conversación aparente. |
| V5 | Egress activo antes del saludo; ambos sentidos de audio, canales correctos, transcripción integrada y tools con argumentos/resultados visibles en la misma traza redactada. |
| V6 | BYE remoto en conversación activa: intención de cierre detectada en ≤5s y cierre de aplicación ≤30s en entorno sano; Server sigue vivo y acepta otra llamada. |
| V7 | Cierre local: BYE/fin observado por cliente, sin apagar AgentServer. Cancelar antes de adopción, entre claim e historial o durante saludo libera recursos propios sin abrir modelo si aún no empezó. Fallo de API de eliminación mantiene intención durable/reintento acotado, sin declarar BYE confirmado. |
| V8 | Corte de red/timeout, job muerto y Egress fallido: estados explícitos, sin declarar captura completa por ver solo COMPLETE. |
| V9 | Fixture de conversación ≤90s: audio delivery=verified ≤120s tras colgar con destinos sanos; API/hash/formato/canales y padre exacto comprobados, sin comando manual. |
| V10 | Dos llamadas SIP y web simultánea: IDs/contenido aislados; cerrar una no corta otra. No acredita carga productiva. |
| V11 | Fallo temporal PG/S3/Langfuse: recuperación durable sin repetir modelo o CRM; mantener missing_trace si falta raíz exacta y tombstones tras purga. |
| V12 | SIP desactivado y activado: regresión de web, consola, ocho tools, historial y grabaciones previas. Números ficticios en sala/identidad/atributos no aparecen como datos técnicos en historial/journal/manifiesto/spans nativos/proyección/evidencia; sin SDP/headers crudos exportados. |
| V13 | Helper repetido no duplica recursos; limpieza scoped conserva trunks/reglas/volúmenes preexistentes. Secretos ausentes de Git y evidencia pública. |
| V14 | Red pública: prueba desde otra red con endpoints/SDP reales y aislamiento de control/DB/Redis/S3. DNS, túnel healthy o web200 no sustituyen audio bidireccional. |
| V15 | Red telefónica: llamada real desde celular/teléfono al número aprobado, ruta del operador correcta, Anita responde, usuario cuelga y audio se publica automáticamente en la misma conversación; luego otra llamada funciona. Requiere participación expresa del usuario. |
| V16 | Perfil VPS amd64: instalación/reaplicación aislada, servicios supervisados y datos vacíos; API/RTC privado, webhook Server→control y Egress→S3/backup alcanzables. Traefik/SSH/volúmenes ajenos intactos. Mac sigue funcionando; no se copian datos humanos. |
| V17 | TLS/SRTP obligatorio, certificado público/hostname válido, rechazo de transporte/media sin cifrar y origen no permitido. Allowlist host/proveedor efectiva, incluidos puertos Docker. DNS-only sin colisiones; snapshot y rollback exacto del número/DNS. Sin permisos externos esta prueba queda pendiente, no aprobada. |
| V18 | Renovación staging y hook de drenado con llamada activa: no se corta, no se fuerza SIGKILL, vuelve handshake/admisión y existe rollback. SSH forwards13000+19090 permiten UI y reproducción firmada; solo UI no satisface el caso. |

El principal verificará los tests pertinentes tras cambios; la regresión completa
se ejecuta al cerrar la implementación transversal. Reportar skips o escenarios
no ejecutados. No comprar número ni usar Twenty real para satisfacer esta matriz.
Una escucha humana y una llamada por operador son validaciones distintas;
ninguna se infiere del fixture SIP. V15 forma parte de la aceptación final por la
aclaración del usuario; no se descarta como evolución opcional.

## Evidencia de implementación (2 de diciembre de 2026)

- Migración aditiva003, claim/reserva/adopción atómicos; tests contra PostgreSQL
  exclusivo, sin Twenty real ni micrófono. Rechazos y carreras de unidad no
  sustituyen todos los negativos de redV2–V4.
- El spike real descubrió que SIP1.22 omite roomCreate en su JWT y que el Server
  fijado deniega crear salas con auto_create=false. Se conservó ese ajuste y se
  añadió proxy RTC privado con validación de JWT SIP firmado/expiración/IDs/
  roomConfig, intención durable y paths/destino acotados. El principal aprobó
  este cambio en el PlanChangeLog antes de implementarlo.
- Fixture real del principal: 4353paquetesRTP enviados,4362recibidos y BYE
  confirmado; sin llamada telefónica ni micrófono. Evidencias privadas ignoradas
  `verificaciones/sip-root-20261202/root-db-proof.json` y `root-proof.json`.
  No publicar su diálogo, audio, nombres de transporte o credenciales.
- El principal desplegó el stack VPS aislado, DNS-only, certificado público y
  trunk Secure. Las pruebas públicas confirmadas se detallan abajo; no acreditan
  todaV14–V18. El corte posterior del principal ya asoció el número al Secure trunk nuevo,
  con verificación de ruta y snapshot original conservado.

Aceptación telefónica V15 completada con dos llamadas humanas consecutivas.
Cualquier escenario de la matriz sin evidencia explícita permanece sin acreditar. UI privada mediante forwards SSH13000+19090. Concurrencia, colgado local, privacidad spawn y JWT anterior ya
tienen las evidencias independientes detalladas a continuación; los tests de
fallos no acreditan por sí solos todos los fallos de red pública.

Regresión del implementador: **244/244 tests**, sin skips, con PostgreSQL
exclusivo de tests (29.595s). `uv lock --check`, compileall y diff-check correctos.
Log privado `verificaciones/sip-full-suite.log`; los tests no usan micrófono ni
Twenty real. El principal conserva su revisión y pruebas independientes.

## Verificación independiente adicional

El principal descargó el audio por la API de medios Langfuse y comprobó su hash,
raíz/session y padre exactos. El audio de86.62s tiene ambos canales activos;
correlación independiente de la voz de entrada .928/.933 y del RTP recibido de
Anita .979. La APIv2 confirmó tres tools con Input/Output y seis inferencias con
IO, sin ejecutar publicación manual. `root-proof.json` privado conserva los
checks; el primer comprobador fue corregido para comparar un tramo de voz y
consultar observaciones sin filtro de nombre heredado.

`root-isolation-proof.json` privado acredita dos SIP y una web activas con IDs
separados; colgar A conserva B+web, y colgar B conserva web. Los tres medios se
descargaron y verificaron por hash/padre exactos. Marcadores independientes de
440/770/1100Hz aparecen únicamente en su canal izquierdo correspondiente:
327/384/197ventanas, cero ventanas puras de otra llamada. Los tres finalized y
verified, publicados aproximadamente1.8–2.0s después del fin de captura.

El mismo JWT web era válido antes de DeleteRoom; con tiempo de vigencia restante
obtuvo404 en validate y falló RTC, sin recrear la sala. Se conservó auto_create=false.
No hubo reinicio de Server por llamada. Para aislar la prueba de la carga del
resto del Mac se optó explícitamente por admisión del fixture de tres jobs; no
es medición de capacidad ni cambia la admisión CPU del agente de producción.

La prueba descubrió y corrigió unicidad global inapropiada de identidades SIP;
PostgreSQL confirmó la constraint y las nuevas pruebas permiten misma identidad
en salas distintas y llamadas posteriores, conservando unicidad web. También
se probó spawn+LogQueueHandler real: clase/código seguros sobreviven IPC sin
mensajes SQL, teléfono ni secretos. Quick detectó cwd de unidades/hook, gate
persistente de parada normal y monitor8081 público. Sol corrigió los tres y el
principal verificó262/262 tests con PostgreSQL real en27.158s,sin skips. Lock,
compileall,diff y cotejo23 valores privados/51 archivos pasaron,ningún hallazgo
diferido. Esa verificación precedió al despliegue; el estado vigente consta abajo.

## VPS y sonda pública nativa confirmados

El principal desplegó íntegramente el stack aislado en el VPS. DNS-only,
certificado público y trunk Secure están creados; el DID ya está asociado al
Secure trunk nuevo con ruta verificada y snapshot anterior conservado. La UI es privada por forwards SSH13000+19090.

La sonda nativa Mac→VPS confirmó TLS1.3 con hostname/confianza pública, Digest,
1250paquetes enviados y1226paquetes SRTP autenticados con PCMU no-cero,
0fallos y BYE confirmado en25.121s. El negativo inmediato SDP RTP/AVP sin SRTP,
con el mismo destino y autenticación, recibió488 explícito. La ACL fue probada
causalmente en la misma instancia: bloqueo al retirar la regla del origen y
recuperación al restaurarla. Estos resultados acreditan esos escenarios públicos;
no sustituyen V15 humana ni escenarios sin evidencia explícita.

El primer probe mediante SIP en Docker del Mac produjo una grabación remota
finalized/verified con ambos canales activos, pero terminó por timeout del audio
de retorno al Mac. Se conserva como limitación de ese fixture, separada del
recorrido nativo exitoso y sin atribuirla al despliegue productivo.

El cliente separado `scripts.sip_tls_client` usa opcionalmente
`uv run --with pylibsrtp==1.1.0 python -m scripts.sip_tls_client`, sin alterar las
dependencias de producción. El principal ejecutó275tests con PostgreSQL real,
32.524s y0skips. Evidencias privadas bajo `verificaciones/sip-root-vps/`; no
publicar audio, credenciales, SDP o headers.

## Renovación, supervisión, backup y corte verificados por el principal

Renovación staging real con `certbot renew --dry-run --no-random-sleep-on-renew
--run-deploy-hooks` y llamada SRTP activa: gate observado, llamada sin corte y,
tras BYE, drenado/reinicio/limpieza del gate y nuevo handshake TLS válido. Timer
habilitado. Restart normal idle también limpió el gate. Firewall.nft inválido
bloqueó arranque SIP; su restauración devolvió TLS. ID/start/restartcount de
Traefik idénticos antes/después.

Fallo S3 inducido en Egress hacia127.0.0.1:9: backup terminal COMPLETE y
recuperación automática del publicador a S3/Langfuse. Tamaño/hash del backup,
S3hash, audio Langfusehash y root/session/padre exactos comprobados; dos canales
16kHz,14.18125s, energías17.1m/2.94m. No hubo publicación manual.

Fixture temporal retirado íntegramente: unidad, trunk, regla y ACL temporal.
Runtime restituido solo a allowlist real; agente de producción registrado y
health privado8081 HTTP200. Helper Twilio `apply --activate-number` terminó0 y
verificó ruta: número asociado al Secure trunk nuevo, snapshot original conservado.
Las dos llamadas PSTN humanas consecutivas fueron confirmadas y verificadas
sin reiniciar los servicios. V15 queda aceptado para este piloto.


## Primera llamada PSTN humana y regresión final

El usuario confirmó que escuchó a Anita y pudo conversar. El principal verificó
cierre `closed/sip_bye`, historial `closed/synced` y captura `unknown` por el
límite ASR ya documentado:7turnos (3usuario/4asistente),4inferencias con IO y0tools.
Audio de45.1610625s `finalized/verified`, dos canales16kHz; descarga/hash y
session/padre exactos comprobados. No hubo publicación manual ni reinicio.
No se publican identificadores, teléfono, diálogo ni datos personales.
La repetición quedó aceptada tras la segunda llamada humana, según la evidencia
de cierre incluida a continuación.

Regresión final del principal:276/276tests,27.408s,0skips con PostgreSQL real;
uv lock, compile y diff correctos. El flag de renovación sin espera aleatoria
ya está instalado en el VPS con hash verificado, sin reiniciar servicios.


## Cierre de aceptación telefónica — 2 de diciembre de 2026

La segunda llamada PSTN humana fue confirmada por el usuario y verificada por
el principal: 175.0008125 s, 20 turnos (9 usuario y 11 asistente), 14 inferencias y
cuatro ejecuciones de herramientas, todas con inputs y outputs en Langfuse.
Historial closed/synced; captura de transcripción unknown por el límite ASR ya
documentado. Audio finalized/verified, estéreo 16 kHz, ambos canales activos y
hash de descarga correcto. Cada llamada tiene call_id, conversation_id, trace_id
y recording_id distintos, con su session y padre exactos. El agente, SIP y el
publicador conservaron sus PID y tiempos de activación entre ambas llamadas;
no hubo reinicio ni publicación manual. Queda aceptada la repetición telefónica
V15 para este piloto. Evidencia privada ignorada: pstn-repeat-acceptance.json.
