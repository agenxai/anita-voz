# Comprobaciones del prompt · 28 de noviembre de 2026

Se usó el modelo configurado `gpt-realtime-2.1` con consultas ficticias por
WebSocket. No se enviaron datos de productores reales, audio del usuario ni
credenciales dentro de los mensajes. Las claves se tomaron del entorno local
para autenticar las solicitudes y no están en los resultados.

## Comportamiento por texto

Los JSON conservan modelo, huella del prompt y respuestas reales, sin un juez
automático. Son muestras exploratorias, no una garantía estadística de calidad.

- `2026-11-28-prompt-bios-inicial.json`: primera ronda, siete casos. Detectó
  preguntas compuestas y una profundización indebida en consultas sobre cultivos.
- `2026-11-28-prompt-bios.json`: diez casos tras ajustar el prompt. Se observó
  identidad BIOS, resumen con corrección de 400 a 450 aves, derivación humana
  prioritaria por mortalidad, ausencia de dosis/productos/precios inventados,
  límites de HubSpot y transferencias, aceptación del productor que compra en
  agropunto, español ante un «hello» aislado, inglés ante petición explícita y
  reconocimiento del alcance ante consultas de cerdos. La consulta de cultivos
  todavía indujo una pregunta de seguimiento fuera del foco.
- `2026-11-28-prompt-bios-foco.json`: cuatro casos después de reforzar el límite
  de cultivos y evitar asumir la especie. La muestra dejó de entrevistar sobre
  papa; mantuvo la corrección de cifras y la derivación urgente, y pidió aclarar
  la especie cuando faltaba. Tras esta ronda solo se neutralizó el ejemplo de
  redirección, de «sus gallinas» a «gallinas de postura», para no asumir tenencia.

Algunas respuestas aisladas superaron la brevedad pedida o combinaron más de
un dato en una pregunta. El prompt guía ese comportamiento; no lo impone por
código. Conviene revisar turnos completos con el saludo inicial y audio real
en la siguiente prueba, sin dar por resueltas esas variaciones.

## Voz

`anita-saludo-colombiano.wav` es una muestra generada con la revisión final del
prompt, salida PCM mono a 24 kHz y voz `marin`. El JSON del mismo nombre registra
la huella, duración y transcripción devuelta por Realtime. La generación no
abrió micrófono ni altavoces. La transcripción permite comprobar el saludo;
el acento colombiano y la naturalidad requieren escucha humana.

En esta comprobación inicial se importó y construyó `AgentSession` con Realtime,
voz `marin`, herramientas vacías y sin transcripción adicional. Los JSON de ese
momento corresponden al prompt anterior a la integración de Twenty.

## Herramientas Twenty · actualización posterior del 28 de noviembre

Se habilitaron cinco herramientas y pasan 17 pruebas locales en `test_twenty.py`.
La prueba real `probar_twenty.py --crear-prueba` ejecutó `crear_empresa`,
`crear_persona` y `crear_oportunidad` mediante OpenAI Realtime y LiveKit, con
entradas por texto, sin abrir micrófono ni altavoces. Se volvió a consultar
Twenty para comprobar una entidad de cada tipo, sus relaciones, etapa `NEW`,
origen `AI_AGENT`, importe cero COP y reuso sin duplicar.

- Empresa: `PRUEBA Anita Voz 65ed8c77`.
- Persona: `PersonaPrueba AnitaVoz 65ed8c77`, correo ficticio en `example.com`.
- Oportunidad: `PRUEBA Oportunidad Anita 65ed8c77`.

`twenty-prueba-resultado.json` conserva las llamadas, respuestas e IDs de estos
registros ficticios. `twenty-esquema-resumen.json` conserva campos y etapas del
OpenAPI autenticado; `twenty-datos-prueba.json` permite repetir el caso. No
contienen API keys. Los registros no se borraron ni se modificaron datos reales.
La prueba no evalúa concurrencia entre llamadas, autorización de productores
ni una conversación completa por audio. Por petición posterior del usuario se
inició el agente interactivo con micrófono y bocinas del Mac para esa experiencia.

En la experiencia posterior por audio se observaron llamadas reales a
`buscar_empresa`, `crear_empresa`, `crear_persona` y `crear_oportunidad`,
seguidas de una confirmación hablada. Esa observación no equivale a una auditoría
de los datos dictados. El usuario pidió colgar; consola detenida con código 0 y
micrófono cerrado. No se reinicia automáticamente.

## Captura comercial proactiva · ajuste posterior

El nuevo prompt deja de exigir pedidos de CRM y títulos dictados. Se prueba
con `probar_flujo_comercial.py`, OpenAI Realtime real en modalidad de texto y
un CRM simulado que no envía solicitudes a Twenty ni abre audio.

Los reportes `flujo-comercial-proactivo-inicial.json`, `ronda2` y `ronda3`
conservan los intentos de ajuste; `flujo-comercial-proactivo.json` corresponde
a la última ejecución. Cada reporte incluye fecha, modelo, huella del prompt,
diálogo, llamadas y argumentos. Las conversaciones y contactos son ficticios.

La primera ronda detectó abreviación del nombre de finca y un mock que exigía
separar nombre/apellido aunque el adaptador admite el nombre completo. Se
corrigieron ambos. La ronda ampliada detectó un intento de continuar una
oportunidad sin persona tras un conflicto de empresa; se reforzó detenerse y
aclarar ese conflicto. También se retiraron preámbulos mecánicos antes de cada
herramienta y propuestas de cambiar el título para eludir un rechazo.

Los checks observan creación proactiva, vínculos y parámetros, cantidad
corregida de 450 a 500 aves, conceptos del título, abstención ante rechazo,
primera frase orientada al veterinario, identidad ambigua, relación con
agropunto y cierre ante un fallo parcial. La revisión manual complementa las
comparaciones de texto; estas muestras no garantizan calidad estadística,
fluidez por voz ni cumplimiento determinista del prompt. El simulador exige
contacto resuelto en la captura automática, aunque el API del adaptador admite
oportunidades sin contacto para otras operaciones explícitas.

La política para distinguir solicitudes legítimas parecidas en llamadas
distintas sigue pendiente: el adaptador actual deduplica por título y empresa.
No se cambió esa política ni se escribieron nuevos registros en Twenty.

La ejecución final pasó los doce escenarios; su huella coincide con el prompt
vigente. Se revisaron manualmente los títulos/resúmenes y cierres. Persisten
algunos preámbulos y respuestas largas pese a las instrucciones estilísticas;
no se considera validada la fluidez por audio. Anita permanece detenida.

## Modularización · actualización posterior del 28 de noviembre

La entrada `agent.py` conserva el comando y ensambla la aplicación desde
`anita/`. El prompt y saludo están en Markdown; herramientas, servicio CRM y
adaptador Twenty están separados. Los nombres de archivos de pruebas citados
en las secciones históricas corresponden a antes del movimiento. Ahora se usa:

```sh
uv run python -m unittest discover -s tests -v
uv run python -m scripts.probar_twenty
uv run python -m scripts.probar_flujo_comercial
```

Pasan 32 tests locales. El prompt, saludo y esquema de las cinco tools se
comparan con la referencia anterior al cambio. Los requests/resultados de ocho
casos CRM también coinciden, incluidos filtros escapados, campos opcionales y
monto cero. Se comprueban arranque/callback importable, sala y pausa del saludo,
fallos HTTP de escritura, sesión HTTP compartida y ubicación de los resultados.

`modularizacion-realtime.json` conserva una prueba real de function calling
con el agente modular y CRM en memoria: empresa, persona y oportunidad
relacionadas correctamente. No abre audio ni hace solicitudes al Twenty real.
Esta prueba de integración no sustituye las doce muestras de comportamiento
anteriores ni afirma calidad de producción. No se inició otra conversación
por micrófono durante la reorganización.

## Actualización de registros · 28 de noviembre

Se añadieron `actualizar_persona`, `actualizar_empresa` y
`actualizar_oportunidad`: ocho herramientas en total. Pasan 60 pruebas locales.
Las cinco herramientas anteriores y el saludo mantienen su contrato; el prompt
ahora espera el contacto o su negativa antes del alta y utiliza los mismos IDs
cuando llegan datos o correcciones después. La memoria entre llamadas no cambió.

`actualizaciones-realtime.json` contiene seis turnos con Realtime real por texto,
servicio CRM de producción y REST simulado. `actualizaciones-twenty.json` contiene
el mismo recorrido contra Twenty: tres altas ficticias y actualizaciones reales,
con lectura posterior para verificar teléfono tardío, nombre/web de finca,
cantidad y preservación de monto, etapa y relaciones. No se modificaron clientes
preexistentes ni se abrió audio. Registros conservados para revisión:

- Empresa: `PRUEBA Finca Corregida d4680b3e`, ID `20f884cf-4898-434c-8a15-4f897054c9f2`.
- Persona: `Ana Prueba`, ID `e00c406b-c9bf-40e5-9ed9-ef2b68255f39`.
- Oportunidad: ID `2cbbd1f8-2917-482a-8382-47a239ccc176`; 550 gallinas de postura,
  `NEGOTIATION`, 1500000.50 COP.

La verificación adicional sobre esos mismos registros pobló secundarios ficticios
y confirmó seis condiciones: enlaces secundarios, etiqueta web, correos y teléfonos
secundarios, apellido y empresa conservados. Restauró después los primarios del
diálogo; dejó secundarios visibles. El informe real incorpora el resultado en
`composites`. El primer intento simulado (`actualizaciones-realtime-inicial.json`)
falló porque la fixture exigía separar apellido aunque el agente admite el nombre
completo; se corrigió la fixture sin imponer esa separación al interlocutor.

`actualizaciones-negativos-realtime.json` conserva tres casos nuevos con Realtime
y CRM simulado: rechazo al registro, urgencia y persona asociada a otra empresa.
Los tres pasaron sin intentos de edición. Esto evalúa decisiones de herramientas;
no acredita autenticación por productor, carga productiva ni fluidez de audio.
El modelo aún puede producir preámbulos antes de las herramientas.

Comando reproducible: `uv run python -m scripts.probar_actualizaciones`; añadir
`--twenty` crea tres registros ficticios nuevos y limita las ediciones a sus IDs.
Ese modo incluye la prueba con compuestos poblados. Los checkpoints parciales
conservan solicitudes e IDs conocidos si falla la ejecución. Los bloqueos de PATCH
incierto se reconcilian solo cuando una lectura verifica los valores pendientes.
La detección de coincidencias por identificadores secundarios sigue pendiente;
las consultas actuales usan exclusivamente los primarios. No hay control de
concurrencia distribuida ni persistencia del bloqueo tras reiniciar.

## Historial persistente · 30 de noviembre de 2026

Desarrollo delegado a GPT-6.1 Sol, seguido de revisión y pruebas independientes.
Resultado final: **95 tests correctos, sin omisiones**, ejecutados con PostgreSQL
17 en una base exclusiva de pruebas. Incluyen las regresiones del CRM y nuevos
casos de captura pública, saneamiento, transacciones, migración, cancelación,
snapshot concurrente, journal, exportación y purga.

La prueba independiente con OpenAI Realtime y ASR reales pasó **10/10** checks.
Usó dos WAV de voz sintética local Paulina como entrada y un sumidero silencioso
como salida; no abrió micrófono ni bocinas. El CRM estuvo simulado en memoria,
sin escribir Twenty. Se guardaron seis turnos y cuatro tools: crear empresa,
persona y oportunidad, y actualizar el teléfono de la misma persona. Una nueva
ejecución de `scripts.historial ver` recuperó texto, argumentos/resultados e IDs
sin duplicados. Conversación: `e4bde1bb-b803-4fcd-a637-fa65d518d0fc`.

```bash
HISTORY_TEST_DATABASE_URL=postgresql://USUARIO:CLAVE@127.0.0.1:PUERTO/BASE_AISLADA uv run python -m unittest discover -s tests -v
HISTORY_TEST_DATABASE_URL=postgresql://USUARIO:CLAVE@127.0.0.1:PUERTO/BASE_AISLADA uv run python -m scripts.probar_historial_audio --solicitud /ruta/solicitud.wav --telefono /ruta/telefono.wav --journal /ruta/pruebas/journal
```

El guion consume OpenAI y espera WAV mono PCM16 a 24 kHz. El escenario es una
cotización de alimento para 450 gallinas de postura de Ana Prueba / PRUEBA Finca
Voz Historial, negativa inicial a dar contacto y después número ficticio reservado
`+12025550142`. La respuesta generativa puede variar entre ejecuciones.

Otra prueba independiente detuvo solo PostgreSQL de pruebas, esperó un evento
confirmado en el journal y terminó el escritor con SIGKILL. Al reiniciar la base,
recuperó los turnos anteriores y posteriores a la caída, marcó propietario muerto
como abandonado y repitió replay sin duplicar. Después de purgar y restaurar el
journal antiguo, la conversación no reapareció: **9/9** checks correctos. No usó
OpenAI, Twenty ni dispositivos. La prueba se coordinó fuera de la suite porque
requiere detener el contenedor y matar un proceso aislado.

Los informes locales `historial-audio-independiente.json`,
`historial-consulta-independiente.json` y `historial-fallos-independiente.json`
permanecen ignorados; no se suben conversaciones, WAV o credenciales a Git.

Límites: SDK/plugin 1.8.13, cierre normal con `capture=unknown` porque ciertos
fallos ASR no son totalmente observables; hueco conocido con `partial`. El audio
sintético no comprueba acento/naturalidad humana ni una sala/SIP real y no genera
un reporte JobContext. El callback y su fallback se verificaron por ensamblaje.
No se midió carga productiva. No hay memoria entre llamadas ni audio grabado.


## Prueba humana posterior del historial · 30 de noviembre de 2026

Por solicitud explícita del usuario se abrió una conversación con el micrófono
y las bocinas del Mac y el Twenty configurado. Se verificó PostgreSQL durante la
conversación y desde otro proceso después de colgar: **34 turnos** (16 usuario y
18 asistente), **343 eventos**, dos respuestas interrumpidas y **cuatro tools**.
Las acciones fueron crear empresa, crear persona rechazado por teléfono inválido,
crear persona con teléfono válido y crear oportunidad vinculada. El intento
rechazado conservó error y el posterior resultado exitoso quedó separado.

El estado final fue `closed`, almacenamiento `synced`, reporte final disponible,
IDs de turno sin duplicados, todos los eventos reconocidos y journal vacío. La
captura conserva `unknown` por el límite ASR documentado. La transcripción y el
informe de esta conversación permanecen locales, ignorados y con permisos 0600;
no se adjuntan a GitHub nombres, teléfonos ni texto del diálogo.

Al cerrar se observó una incidencia en la consola legacy del SDK 1.8.13:
callbacks sounddevice intentaron usar el event loop cerrado y el proceso siguió
abierto. Tras comprobar que el historial había finalizado, se terminó el proceso
y se verificó su ausencia. Debe corregirse la liberación de audio antes de dar
por validada la operación productiva. No se modificó el SDK ni se reinició audio.

## Audio privado y SeaweedFS · 1 de diciembre

La rama `feat/audio-langfuse-seaweedfs` depende del PR #4. Operación, límites,
recuperación, purga y corte/rollback: [manual](../docs/grabaciones-locales.md).
Los reportes y WAV siguientes son **ficticios**, locales e ignorados; no contienen
una llamada humana importada. Ningún test abre dispositivos ni escribe Twenty.

- `recordings-spike-storage.json`: 130 objetos paginados/binarios/metadata/tags,
  copia/hash y rollback con nuevas escrituras; firmas/CORS/Range.
- `recordings-sigkill.json`: recuperación desde proceso nuevo, WAV parcial,
  raíz ausente no recreada y lease liberado.
- `recordings-purge-exclusive.json` / `recordings-purge-shared.json`: unlink propio
  respaldado y verificado, reupload de la misma hash en otra raíz sin devolver
  adjunto viejo; conservación de otra observación+dataset cuando hay dos refs.
- `recordings-realtime-final.json`: 32 checks con CRM en memoria, PCM real de
  ambos canales y saludo correlacionados 1.000, captura finalizada, entrega
  verificada y cierre 2.711 s. CID 55ec74d5-91e4-4751-8345-07c548b60dde.
- `recordings-suite-final.log`: 169 tests completos con PostgreSQL aislado,
  sin skips, 25.953 s; código y schemas comerciales conservados.

El principal descubrió y corrigió mediante feedback un falso verde inicial:
canales/header no prueban señal. Los ensayos anteriores a R11 no acreditan voz.
El harness final decodifica PCM y exige RMS/actividad, duración y correlación con
ambos fixtures y con el saludo. No equiparar esta prueba a escucha/aceptación
humana, captura acústica perfecta, sala/SIP o producción. El corte real y la
aceptación humana quedan documentados aparte por el agente principal.

### Revisión independiente tras R11

El principal repitió el flujo con un CID propio
`75f8e20d-a058-4fef-88e2-bcaccc7ef82c` y traza
`08b63da2ced83ad5e398b31efb562dbb`: **32/32 checks**, PCM de 79.1608 s,
correlación con cada fixture y saludo 1.000, cierre 2.456 s. La recuperación
independiente offline/reintento pasó 11/11 con identidad y tiempos inalterados.
El reproductor avanzó silenciado con `readyState=4`. La suite independiente
pasó **169 tests sin skips en 23.989 s**. Los ensayos iniciales que solo comprobaban
formato permanecen invalidados como evidencia de señal; R11 queda resuelto.

La preparación del corte real cuenta con respaldo verificado de cinco volúmenes,
restauración lógica PostgreSQL aislada y 78 objetos copiados con hash/metadata
exactos, manteniendo MinIO intacto. Arranque, reinicio y prueba sintética del
montaje final siguen bajo validación del principal. Este resumen no contiene
voz, diálogo, datos personales, fixtures o URLs firmadas, ni acredita aceptación
humana o corte finalizado.

### Montaje real y cierre técnico después de R12

El principal verificó la suite final de **171 tests, sin skips, en 26.045 s**.
R12 añadió limpieza de ambos pipes y del descriptor Process al fallar creación
o spawn de workers, con terminación del hijo parcialmente arrancado y error
saneado; dos pruebas cubren seis escenarios. Captura y harness se conservaron.

El corte real a SeaweedFS y el reinicio están comprobados. Respaldo privado de
cinco volúmenes, con restauración lógica de PostgreSQL real en aislado, en
`recordings-infra/backup/root-20261201/`. Los 78 objetos originales conservan
hashes/metadata después de la nueva llamada y el reinicio; ahora hay 87 objetos
en destino. Metadata de tres trazas anteriores: 30/74/36 observaciones idénticas,
sin leer ni reexportar su diálogo humano. MinIO/volumen original conservados;
puerto temporal cerrado, S3 anónimo 403 y CORS local correctos.

La prueba ficticia del montaje real usa CID
`85354f61-6b3e-4dbd-b854-ccf5f168046e`, traza
`0e3f25f69731d4417c2fede2656ebc2b`, observación `6e3c2b91d7564c67`:
**32/32 checks**, PCM 71.9907 s, correlación con ambos fixtures y saludo 1.000,
cierre 3.055 s. `audio-final-root.json`, local e ignorado, acredita **10/10**
verificaciones posteriores al reinicio.

Operación real: UI 3000 y S3 9090, ambos en loopback. Usar siempre los dos archivos
de entorno y `compose.seaweed.yaml`, según el [manual](../docs/grabaciones-locales.md).
Estado implementada y validada técnicamente, incluida UI final tras reinicio.
El principal reprodujo el archivo completo de 71.990688 s en localhost:3000,
`readyState=4`, `ended=true`, `error=null`, `muted=true`. Screenshot privado
ignorado `audio-final-ui-root.png`; pestaña abierta como entregable. No se afirma
escucha humana; solo la llamada humana posterior de aceptación queda pendiente.
No se incluyen fixtures, audio, diálogo, datos personales, claves ni URLs firmadas
en este resumen versionado. No implica validación de sala/SIP o producción.


### Corrección del cierre por Ctrl+C y recuperación parcial

La llamada humana de aceptación posterior encontró un fallo no cubierto por el
ensayo anterior: SIGINT de la terminal alcanzaba al encoder del mismo grupo y
podía dejar un header WAV sin cerrar, aunque el proceso principal y el historial
terminaran. Por eso los resultados sintéticos anteriores no acreditan aceptación
humana completa. La corrección bloquea SIGINT durante spawn e instala SIG_IGN en
los hijos de audio; el padre conserva IPC/deadline/kill/reap. No se reinició audio.

El principal repitió independientemente SIGINT al grupo con tres retardos
(0/.3/1 s): 3/3 finalized/cause none, PCM exacto ambos canales e hijo recogido;
cierres 1.108/.826/.807 s. Evidencia privada ignorada `audio-sigint-root.json`.
La suite específica nueva cubre bootstrap con señal pendiente, restauración de
máscara ante fallo spawn, recuperación parcial/reintento, formato ajeno, identidad,
actividad, tombstone, capacidad, backup discrepante y borrado de copias administradas.

La recuperación explícita por el operador conservó exactamente el archivo original
y verificó PCM idéntico al respaldo previo: 215.06125 s, `partial/encoder_failed`.
La entrega posterior llegó `verified` con los IDs originales y la UI muestra el
adjunto; no se da por comprobada escucha humana ni continuidad perfecta. Ningún
byte de voz, diálogo, argumento humano o respaldo forma parte de este resumen.


### R13 · señales del grupo y recuperación de encoder fallido

Suite final del implementador: **179 tests sin skips en 24.811 s**, con PostgreSQL
exclusivo de tests. Suite específica nueva: **8/8 en 2.723 s**. `compileall`,
`uv lock --check --offline`, ayuda CLI y `git diff --check` correctos. Un intento
previo falló por wakeup del fixture macOS; se corrigió exclusivamente a
`loop.add_signal_handler` y se repitió completa. No se cambió captura para ocultarlo.
El principal ya había pasado 3/3 señales al grupo con su fixture independiente.

La recuperación operativa humana preservó PCM y original exactos, quedó
`partial/encoder_failed`, entrega `verified`. El implementador no leyó ni tocó
esa grabación. La aceptación de escucha humana no se da por completada con esta
reparación; no se iniciaron dispositivos, OpenAI o Twenty en las pruebas nuevas.

### Salas web y audio automático · 1 de diciembre de 2026

Montaje aditivo Server/Redis/Egress propios, starter oficial fijado y control
PostgreSQL separado; interfaz3004/control3005 por puertos previos ocupados.
La matriz completa [salas-web-validacion.md](../docs/salas-web-validacion.md)
distingue efectos reales, fakes, reloj acelerado y pendientes por cadaV01–V20.
Manual: [salas-web.md](../docs/salas-web.md).

Suite final del implementador: **213 tests sin skips,25.649s**, con PostgreSQL
exclusivo. Frontend Node24/pnpm9.15.9: frozeninstall/build/lint y7tests que ejecutan
handlers reales. Lockoffline/compileall/diffcheck correctos. Secretos/configs,
fixtures completos, audio y reportes permanecen privados e ignorados.

Evidencia técnica principal del flujo nuevo:

- Transporte primario: OGG4.241125s, dos canales/16k;440/880Hz con separación
  1720x/2133x y comienzo alineado≤10ms, descargado S3 por implementador/principal.
- Comercial **PROCESS** CID`2e5ce350-e698-47fb-ab01-40df8bc8e46d`:
  82.320375s, tres altas y actualización tardía sobre la misma persona,4tools
  únicas con IO; finalized/verified12.04s, saludo correlación0.989 y frases
  0.882/0.932. Historial/trace/API/hash y Messages/tool UI contrastados por principal.
- Browser normal: micrófono ficticio, streams nativos ambos roles y audio11.13s.
  Dos llamadas posteriores abortaronHTTP/end: pistas ended0.5/0.6ms, cierre
  1.094/1.070s, entrega14.199/11.145s,IDs distintos sin reiniciar servidores.
  Reporte `salas-browser-2026-12-02T02-22-38.555Z-abort-end.json`.
- Dos salas simultáneas: CIDs`3ce7182d-6ec4-45d1-908e-025f6cd5cb82` y
  `7578e85c-7145-490d-a583-70f3829e85a5`; A cerró32s antes queB,
  IDs/tool_call_ids disjuntos, marcadores1400/2100Hz separados134x/132x.
  Ambasverified12.04/13.07s; `salas-concurrencia.json`.
- BackupS3: destino inválido solo en requestfixture, EgressCOMPLETE con backup
  privado; recrear Egress y retomar automáticamente, sin uploadmanual.
  CID`a2e30dda-c6c4-4941-a2df-6cc654a67daa`,
  `salas-backup-reinicio.json`; principal verifica hashes y conservación exacta
  de78objetos anteriores con metadata/tags.
- SIGKILL real de jobPROCESS: CID`79dc2017-cf04-4405-a74c-5b37e591d05d`.
  PIDausente comprobado y journal scoped recuperado; historyabandoned/unknown,
  OGG/WAVcustodiados conhash, partial unilateral,0intentosupload y0tools.
  Padre exacto nunca exportado→missing_trace sin fabricarlo. Solo el deadline
  diezminutos se aceleró mediante timestamp del fixture cerrado, explícito en
  `salas-job-sigkill.json`; recuperación/cierre6.62s reales.
- Reinicio backend/publicador+testPG+Langfuseweb con pendiente cerrado y padre
  existente: CID`1c06c0a1-1b0c-48f4-bb40-dba0608c5efc`, automáticamenteverified,
  API media/root/padre y hash correctos, eventos/tools sin cambio.
  `salas-reinicio-destinos.json`; fixture solo saludo conserva partial veraz.
- Decoder512MiB/swap/32PIDs/networknone/readonly: SIGKILL padre+DockerCLI,
  cleanup de huérfano y entrada inválida real rechazados sin residuos.
  `salas-decoder-sigkill.json`, `salas-decoder-invalido-principal.json`.

Timeoutpostaccept CreateRoom/Dispatch/StartEgress, webhook firmado sinroom,
monotonía terminal, claim/leases, cierreB mientras uploadA bloqueado, cuotas,
backoff5intentos y purga concurrente se cubrieron con PG real y efectos externos
simulados. No se presentan como fallos de red inyectados contra servicios reales.

Validación adicional solicitada antes de revisión: señales Egress22/22 reales
con silencio/solapamiento/corte/republicación (`salas-senales-republicacion.json`,
contraste `salas-senales-principal.json`), y purga v2 durante tonos activos contra
S3 primario/backup (`salas-purga-v2-real.json`). Primario y backup16014B+EG.json
retirados; dos protectores v1 con asociaciones compartidas reales (other_refs2),
API/hash/catálogo y22objetos anteriores intactos. Temporales locales eran canarios
administrados. Pendiente explícito: aceptación humana posterior. No hubo micrófono/bocinas humanos ni Twenty real. Los servicios sintéticos
Python/web se detienen al entregar; Docker local se conserva para verificación
independiente del principal, sin eliminar datos/volúmenes/credenciales.


Cierre técnico adicional de salas: reconexión real final
`salas-browser-2026-12-02T02-59-05.181Z-reconnect.json`: pausa exclusiva de
Server12.061s+cierreWS, RTP estancado e ICEdisconnected; recuperación1.004s con
CID/job/root/observación/RID/Egress y PIDs/uptime idénticos. UIReconectando tras
corregir la etiqueta SignalReconnecting; no se cambió token/sesión/inputgate.
Micrófono3.3ms, cierre1.065s y audioverified11.156s. Reportes fallidos previos se
conservan y no cuentan como pases; CDP no cortabaUDP, y un helper del harness
necesitó str(UUID). El corte real afecta también agente/Egress, no solo navegador.

El principal contrastó purga real en `salas-purga-principal.json`, señales en
`salas-senales-principal.json` y reconexión con API/hash. APIv2 puede mostrar
versiones físicas transitorias del mismo observation_id (dos observadas tras
reconexión), con raíz/padre/tipo idénticos; no son dos adjuntos lógicos ni garantía
de exactly-once. Se conserva el límite de deduplicación eventual existente.

Regresión final tras `room_missing`: **213/213 sin skips en25.649s**, incluidos
25tests focalizados de fallos/startup en0.982s. El caso nuevo conserva entrega
pendiente hasta Egress terminal y evita ListParticipants404/recreación indefinida.
Backend no cambió durante la medición de reconexión. Frontend corregido pasó
build/lint y7/7tests; sintaxis y6checks puros del harness también correctos.
Contraste final de reconexión: `salas-reconexion-principal.json`.

### Revisión adicional de salas y parches

Tres hallazgos confirmados y corregidos: aislamiento de jobs rechazados, captura
no iniciada con reserva pendiente y conservación del manifiesto publicado ante
fallo SQL. El principal leyó los parches y ejecutó **218/218 sin skips27.165s**
en `salas-suite-principal-post-review.log`; la segunda inspección independiente
confirmó su resolución. Frontend **7/7 sin skips3.486s**, install frozen,
build/lint, lock y compileall correctos.

Las nuevas pruebas usan claim/reservas PostgreSQL reales y, para fallos SQL
posteriores a publicar, Processor/archivos reales con destinos y efectos SQL
simulados. No se afirman fallos físicos de PG para estos dos casos. Los informes
y audios siguen privados e ignorados; la escucha humana requiere otra petición.

Último E2E independiente: `salas-principal-post-review.json`, audio52.4605s,
cuatro turnos/tres tools, closed/synced, entrega automática14.075s y media_id
conservado. Hash original/WAV y parentSPAN comprobados por API; una identidad
lógica de observación, con versiones físicas temporales por deduplicación
eventual de Langfuse. Sin publicación manual, reparación o audio humano.

## Telefonía SIP (2 de diciembre de 2026)

La implementación añade `tests/test_sip.py` (identidad, cuota, replay/claim y
fixture Digest401/407) y `tests/test_sip_infra.py` (render aislado, bootstrap,
prerrequisitos y rollback Twilio incluido el borrado de VoiceApplicationSid).
Los tests con DB usan exclusivamente `HISTORY_TEST_DATABASE_URL` aislada.

`verificaciones/sip-root-*` y `sip-infra/` son privados/ignorados: incluyen WAV/
PCMU ficticios, credenciales, inventario y diagnóstico stderr acotado. No subirlos.
No atribuir INVITE/audio/BYE, publicación ni aceptación PSTN a los tests simulados.
El spike real del principal detectó incompatibilidad entre creación nativa SIP y
`room.auto_create:false`; se implementó proxy RTC privado de admisión firmado,
pendiente de contraste real y matrizV1–V18. No se habilitó auto_create global.
Ver `docs/sip-local.md` y `docs/telefonia-vps.md` para límites/operación.

Regresión del implementador:244/244 sin skips con PostgreSQL aislado,29.595s;
lock/compileall/diff correctos. Log privado ignorado `sip-full-suite.log`.
La revisión independiente y la aceptación externa siguen separadas.

## Langfuse público · implementación local

El addon y su operación se documentan en `docs/langfuse-publico.md`.
Pruebas dirigidas: `python -m unittest tests.test_langfuse_publico tests.test_sip_infra -v`.
Incluyen coordinación entre procesos reales con admisión pausada antes de fila,
exclusión de mantenimiento, gate ajeno y fallo conservador, además de overlay,
drift, opt-in exacto y colisión DNS sin escrituras. NGINX fijado validado con
`-t` real como UID101, raíz readonly y todos los temp paths en tmpfs. Sin DNS,
deploy, llamadas o publicación desde el implementador. Aceptación externa,
PostgreSQL/regresión completa y comprobación del audio corresponden al principal;
no inferirlas de estos checks. Evidencias reales permanecen privadas e ignoradas.


### Aceptación independiente del acceso público

287/287 tests sin skips, PG exclusivo55432 y test Docker real habilitado;29.194s.
Lock/compileall/diff y escaneo229 archivos/37 valores de credenciales correctos.
Dos revisiones quick corrigieron coordinación de admisiones/renovación, ingesta
pública, web gate, readiness, estado de recuperación y tmpfs Compose.

Login HTTPS/cookie segura y denegación anónima comprobados desde Internet;
registro público desactivado. Dos grabaciones PSTN anteriores verificadas por
hash y Range, sin mover objetos; medio de tonos nuevo publicado automáticamente
con raíz/sesión/padre correctos. Firmas inválidas/expiradas, métodos/prefijos y
CORS ajenos denegados. Rollback, reaplicación del addon y del instalador privado
comprobados en VPS sin reiniciar Agent/SIP/Server/Egress/Traefik ni almacenes.
Nueve puertos TCP privados inaccesibles. Estado final público habilitado y gate
retirado; datos/credenciales conservados. Sin nueva llamada humana o carga.
Una solicitud de medios agotó el límite30s de verificación; la nueva ejecución
con90s verificó los11.2MB en28.683s con hash íntegro, sin cambio del producto.

Evidencias privadas ignoradas: `langfuse-publico/{external-proof,tls-proof,dns-proof,secret-scan}.json`,
`langfuse-publico/regression-compose-final.log` y
`sip-root-vps/public-langfuse-{new-media,ops-proof}.stdout`.
No incluyen audio ni diálogo; no versionar reportes ni credenciales.

## ElevenLabs · 3 de diciembre de2026

`anita/voice.py` y `scripts/probar_voz.py` añaden selección explícita y probes sin
hardware. El implementador comprobó plugin1.8.13 streaming real con Flash2.5/es y
voz principal configurada:22frames PCM,3.683s de audio22050Hz mono, primer frame
observado0.870s. WAV/JSON privados ignorados0600 en
`voz-plugin-implementador.{wav,json}`. No hubo escucha humana ni escrituras CRM.
Los tiempos describen una sola muestra, no un SLA. Las pruebas independientes,
Langfuse/publicación automática/VPS y aceptación de voz humana se registran por
el principal por separado. La muestra del plugin no acredita por sí sola V4–V12.

E2E del implementador `voz-e2e-implementador.json` (privado0600): entrada de dos
WAV ficticios existentes a OpenAI Realtime texto y ElevenLabs reales,21.0s de
salida a sumidero silencioso, diez comprobaciones correctas, alta de persona y
actualización tardía sobre el mismo ID en CRM simulado, turnos recuperados de
PostgreSQL exclusivo. No acredita publicación automática ni Langfuse: estas
aceptaciones siguen a cargo de las pruebas independientes del principal.
Suite del implementador:302/302 sin skips con PostgreSQL y Docker reales en
30.214s;17/17 pruebas focalizadas de voz después de feedback del gate y logs.
Lock/frozen/compile/diff correctos y escaneo239archivos/30valores privados sin
coincidencias antes del cierre documental. `pylibsrtp1.1.0` se instaló solo en el
entorno como probe opcional para evitar skip; no pertenece al lock del producto.


Revisión y verificación independiente final: **305/305 sin skips**, 30.315 s;
lock/frozen/compile/diff correctos. Se corrigió el timeout HTTP−1 del plugin y
se probó su retry limitado sin replay parcial. Dos llamadas de sala aislada con
Realtime+Eleven+Egress reales y CRM simulado conservaron seis turnos/cuatro tools
cada una, IO/metadata/correlación y audio finalized/verified automático; hash y
ambos canales contrastados con señal conocida y audio recibido. Messages y WAV
visibles en UI. Cancelación antes del audio y durante Eleven real, con segunda
respuesta en la misma sesión, correctas. V11 remoto: código instalado en idle,
activación/reapply/rollback/reactivación correctos; Eleven principal activo,
config0600, SIP/publicador conservados y gate ausente. Evidencias privadas en
`voz-elevenlabs-principal/`; resultados y límites en la validación de la spec.
Escucha/acento humano V12 pendiente; sin micrófono, Twenty real ni carga.

Sonda final del VPS: CID8dbce214-d3a4-4574-808e-c9b9136a5c5f,
trazad2712c4241dc57e5d0103eb8de8726f3, diez comprobaciones correctas y publicación
automática/hash del saludo con Eleven; entrada silenciosa, captura parcial
unilateral esperada. Se corrigieron permisos0700/0600 del paquete nuevo a
0755/0644, sin cambiar credenciales0600; import comprobado como usuario del
servicio e instrumentación retirada con SHA exacto. Prueba completa por PSTN y
aceptación de acento siguen pendientes del usuario. Transporte y PG exclusivos
locales detenidos, volúmenes conservados y fixtures cerradas.

## Users de Langfuse por origen SIP · 3 de diciembre de 2026

GPT-6.1 Sol implementó; principal revisó, dio feedback y verificó 317/317 tests
sin omisiones con PG exclusivo/Docker. Ingesta real con identidades ficticias
aisladas y tareas superpuestas, dos llamadas SIP completas con Realtime/Eleven,
CRM en memoria, herramientas y audio automático, incluido reinicio de publicador
antes de la entrega. Audio legacy compatible y tokens sin doble conteo.
Users comprobado en UI; costo no calibrado por falta de precio local del modelo.

Activación VPS selectiva, reapply, rollback de código/configuración y reactivación
correctos; solo agente/publicador recargados. El usuario completó dos llamadas
PSTN desde el mismo teléfono: un userId, dos sesiones, ambas closed/synced y
grabaciones finalized/verified automáticas. Reportes sin teléfono ni contenido,
audio/transcripción humanos fuera de Git. Sin backfill ni memoria entre llamadas.

Evidencia privada en `langfuse-users-principal/`; criterios, correcciones y límites
en `docs/specs/spec-langfuse-users-telefono/validacion.md`. Tracking activo en el
VPS; fixtures locales cerradas y PostgreSQL exclusivo de tests detenido con su
volumen conservado. No se iniciaron micrófono/bocinas ni escrituras Twenty desde
las pruebas automáticas.
