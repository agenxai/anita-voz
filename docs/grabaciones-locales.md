# Audio privado de consola y SeaweedFS

La captura está apagada por defecto. El audio es **original**: una voz y sus
nombres/contactos pueden escucharse aunque el texto de Messages esté redactado.
No se grabaron ni importaron conversaciones humanas anteriores. Una llamada
humana nueva requiere que el usuario pida iniciar Anita; informar la grabación,
listar dispositivos y comprobar el cierre del proceso al colgar.


## Estado real validado · 1 de diciembre de 2026

El principal completó el corte a SeaweedFS y comprobó el reinicio. El montaje
habitual mantiene UI en `http://localhost:3000` y S3 privado en loopback 9090;
no se necesita conocer endpoints internos para usar el agente o procesar audio.
Se conserva el volumen MinIO original para rollback y su puerto temporal 19001
está cerrado. El respaldo privado de cinco volúmenes y la prueba de restauración
están en `recordings-infra/backup/root-20261201/`.

Los 78 objetos originales conservan hashes/metadata después del reinicio (87 en
el destino tras la prueba nueva); metadata de trazas anteriores 30/74/36 intacta.
La llamada ficticia final del montaje real pasó 32/32 y la comprobación posterior
al reinicio 10/10. Tras R12, 171 tests independientes sin skips correctos. La UI
final reprodujo el archivo completo después del reinicio, silenciada y sin error;
La aceptación humana posterior detectó un fallo de cierre por Ctrl+C, descrito
abajo; no se considera aceptada todavía. No se abrió micrófono ni se importó
diálogo humano en las pruebas sintéticas anteriores.

## Captura y consulta

Después de preparar y verificar SeaweedFS/Langfuse, la consola conserva el mismo
comando y añade la opción explícita de captura:

```sh
uv run agent.py console --record --input-device ID --output-device ID
```

`agent.py` intercepta `--record`: **no activa RecorderIO nativo**. SDK 1.8.13 usa
una cola sin límite y un encoder thread sin deadline. SP-1 eligió wrappers sobre
`io.AudioInput`/`AudioOutput` y eventos públicos `playback_started`,
`playback_progressed`, `playback_finished`. No se leen/escriben privados SDK.
`session.start(record=False)` conserva desactivada la exportación LiveKit Cloud.

El archivo es WAV PCM 16 estéreo a 16 kHz: canal 0 usuario, canal 1 Anita. La entrada
usa reloj de muestras anclado a llegada UTC y nunca retrocede ante un backlog;
los huecos >100ms reanclan hacia adelante. Deshabilitar entrada durante saludo
no captura voz del usuario. La salida solo se coloca por señales de reproducción,
recortando cola no reproducida al interrumpir; no mide recepción acústica humana.
Un dispositivo sin progress usa posición final y timestamp inicial/final.

Después de cerrar la conversación, en **otro proceso**:

```sh
uv run python -m scripts.grabaciones listar
uv run python -m scripts.grabaciones procesar
uv run python -m scripts.grabaciones ver RECORDING_UUID
uv run python -m scripts.grabaciones reintentar RECORDING_UUID
```

`procesar --passes 5` hace como máximo cinco barridos separados 5 s; cada tarea
admite cinco intentos automáticos con backoff. Agotarlos requiere `reintentar`.
No hay transferencias de red en callbacks, ni un upload daemon del agente.
Procesar no usa OpenAI, audio/dispositivos ni Twenty.

Abrir Langfuse→sesión `conversation_id`→traza→SPAN `anita.recording`→**Output**
o **Media** y pulsar el reproductor. Messages e IO siguen en esa misma traza.
La observación es SPAN técnico, sin generaciones/tools/tokens artificiales.
Tiempos de captura y entrega son independientes; tiempos/IDs de observación se
persisten para reintentos. El constructor OTLP es propio y de esquema cerrado;
no se relajó la allowlist del exportador de diálogo.

## Límites, cierres y recuperación

Una captura simultánea por spool, máximo 30 min o100MiB, spool1GiB y margen libre
512MiB. WAV a 16 kHz estéreo consume64kB/s: tamaño puede terminar antes que 30 min.
Variables `.env.example` permiten reducir límites; duración/tamaño no exceden
los máximos de esta versión. No se borran pendientes para admitir otra llamada.

La cola es socket UNIX datagram con buffers de 2 MiB por socket, paquetes≤8KiB
y fragmentos≤40ms;
output pendiente ≤2 MiB. El escritor/resampler/validador está en un proceso
terminable. Saturación/encoder/disco marcan parcialidad y dejan seguir la charla;
duración/tamaño solicitan cerrar la prueba. No se hace fsync en frame callbacks.
El watchdog persiste errores fuera del hotpath mediante proceso con deadline;
un SIGKILL anterior deja el manifiesto inicial `recording`, nunca `finalized`.

Cierre de captura+manifest≤5 s adicionales al presupuesto existente. Un encoder
atascado se mata y recoge. Si no se logra persistir el cierre dentro de plazo,
se devuelve `unknown/manifest_close_unconfirmed`; el registro inicial se recupera
como huérfano. No quedan threads de codec ni ejecutores de filesystem abandonados.
La issue1 del modo consola legado sigue pendiente de aceptación humana de
liberación de dispositivos; un archivo válido no la acredita.

`recordings/UUID/` contiene `manifest.json`, `audio.wav`, lock y, cuando aplica,
tombstone/backup de asociación. Directorios 0700/archivos 0600 desde creación;
SDK nativo no genera reportes JSON adicionales en esta ruta. Si se usa grabador
nativo por fuera de `agent.py`, su reporte no redactado queda fuera del contrato.
No seguir symlinks ni aceptar rutas del manifiesto. IDs opacos, sin nombres o
contactos en rutas. Datos ignorados por Git; no versionar exports/manifiestos.

Estado `finalized` exige cierre y archivo decodificable, **no cobertura acústica
certificada**. Huérfano con PCM recuperable queda `partial/process_ended`;
archivo ausente/truncado/encoder muerto quedan visibles. El upload valida formato,
hash y tamaño en otro proceso terminable, antes de red. PUT se realiza en proceso
terminable y bloques64KiB; intento completo≤120 s, concurrencia1, sin URL persistida.
PostgreSQL debe confirmar identidad inicial `recording` y traceID antes de
publicar; manipular solo un campo del manifiesto no permite elegir otra traza.
La raíz original debe existir en API v2; ausente queda `missing_trace`, nunca se
reconstruye. Reintentos reusan mediaID/hash y observationID; dedupe eventual,
ninguna promesa de entrega exactamente una vez.

### Ctrl+C y recuperación explícita de encoder fallido

La aceptación humana detectó que Ctrl+C enviado por la terminal al grupo entero
podía matar el encoder antes de cerrar el header, aunque el proceso principal y
el historial cerrasen bien. Los hijos de captura/IO/upload ahora ignoran SIGINT;
el padre controla su cierre por IPC y conserva la terminación forzada por deadline.
SIGINT queda bloqueado durante spawn, hasta instalar esa política en el hijo,
para cubrir también el arranque. Las pruebas usan grupos nuevos de procesos y PCM
sintético, sin micrófono, bocinas ni OpenAI. Esto no certifica aún otra llamada humana.

Si la grabación cerrada tiene `cause=encoder_failed` y conserva PCM propio:

```sh
uv run python -m scripts.grabaciones recuperar-pcm RECORDING_UUID
uv run python -m scripts.grabaciones ver RECORDING_UUID
uv run python -m scripts.grabaciones procesar RECORDING_UUID
```

`recuperar-pcm` no sube ni abre audio. Exige identidad y conversación cerrada en
PostgreSQL (lee solo metadata/lifecycle), encoder ausente, locks de captura y RID,
sin tombstone ni medio ya entregado. Valida el header fijo PCM propio, privacidad,
tamaño y capacidad; no convierte un contenedor arbitrario. Copia primero todos los
bytes originales a `audio-original.wav` 0600, fsync; genera una copia reparada en
bloques de 64KiB y reemplaza `audio.wav` atómicamente. Solo corrige longitudes y
omite como máximo tres bytes del último sample estéreo incompleto. Las muestras
completas se conservan. No prueba que falte o no una cola sin escribir.

El resultado es siempre `capture=partial`, conserva `cause=encoder_failed` y deja
`delivery=pending`; **nunca finalized**. Un reintento verifica que el archivo actual
coincida con el original o su reparación determinista. Discrepancias abortan.
Operación de archivos terminable ≤10 s y presupuesto total de recuperación ≤15 s;
una interrupción deja original/temporal privado recuperable, sin publicar.

El respaldo `audio-original.wav` y temporales administrados `audio-original.tmp`
y `audio-recovery.tmp` cuentan en el spool y se eliminan tanto por `purgar-local`
como por una purga remota completada. Un respaldo operativo independiente fuera
del spool tiene su propia retención: estos comandos no lo borran. El operador
puede conservar uno antes de una recuperación; nunca versionarlo ni exportarlo
como evidencia. Esta corrección se ensaya únicamente con fixtures ficticios;
la recuperación de la llamada humana corresponde al operador autorizado.

El operador ya ejecutó la recuperación de la llamada fallida y verificó de forma
independiente que el PCM completo coincide con su respaldo previo y que
`audio-original.wav` conserva exactamente el archivo original: 215.06125 s,
`partial/encoder_failed`. La entrega posterior quedó `verified`, con los mismos
IDs, y la UI muestra el adjunto. Esto no acredita escucha humana ni continuidad
perfecta; no se reinició micrófono/audio para corregir este fallo.

## Borrar y cancelar

```sh
uv run python -m scripts.grabaciones cancelar RECORDING_UUID
uv run python -m scripts.grabaciones purgar-local RECORDING_UUID
```

Cancelar escribe primero un tombstone durable y no borra por sí solo. Una captura
activa debe cerrarse; su lock no se fuerza. `purgar-local` exige subida verificada
o `--allow-only-copy`, que reconoce borrar la única copia local no verificada.
No elimina el medio remoto. El manifiesto saneado permanece para auditoría.

Purga remota requiere **ventana de mantenimiento quiescente**, detener todos los
emisores y drenar/preservar colas. No basta el lock local: Langfuse no lo obedece.
Con web disponible para API, no debe haber agentes/uploaders/ingestiones nuevos:

```sh
uv run python -m scripts.grabaciones purgar RECORDING_UUID \
  --writers-stopped --storage-env recordings-infra/seaweed.env \
  --postgres-container anita-langfuse-postgres-1
```

Secuencia: tombstone→lock→identidad PostgreSQLhistorial→retirar token propio OTLP→
API v2 confirmaOutput removed→preflight imagenexacta4.90/esquema→backup privado de
la asociación→SQL parametrizado elimina **solo**
`observation_media(project,trace,observation,media,field='output')` propio (0/1,
ambigüedad aborta)→volver a contar todas asociaciones de observación/traza/dataset.
No se elimina otra asociación ni se modifican tablas `media`,trazas o datasets.
Es la única excepción de SQL de escritura, aislada al comando de mantenimiento:
la API pública4.90 no ofrece DELETE y retirar token deja el adjunto Media vivo.
El agente no importa el adaptador ni recibe credenciales S3 de mantenimiento.

Si hay otras referencias, `shared_retained` conserva objeto y otras vistas. Si
es exclusivo, PATCH público marca410 (evita uploadUrl=null obsoleta al reusar hash),
S3DELETE y HEAD404 verifican eliminación; luego borra copia local. No se borra
la fila metadataMedia; una restauración de respaldo requiere reconciliar
asociaciones/tombstones antes de reactivar emisores. El backup de la asociación
no se restaura automáticamente. UI propia no conserva adjunto tras unlink aunque
otra conversación vuelva a subir bytes idénticos. Purga interrumpida permanece
pendiente/fallida y se puede repetir; tombstone siempre bloquea procesadores.

La purga de historial existente **no** es borrado global. También hay que tratar
Langfuse, copias locales, respaldos y MinIO conservado por migración. Un backup
puede contener el audio original; estos comandos no lo borran silenciosamente.

## Infraestructura y migración

SeaweedFS comunitario Apache2.0 release4.56/digest multiarch fijado en
`compose.seaweed.yaml`; no AWS, AIStor ni Langfuse Enterprise. UI autenticada,
S3 con firma, puertos web/S3 solo loopback. Backend eventos interno
`http://seaweed:8333`; medios firmados `http://localhost:9090`, endpoint interno
separado soportado por Langfuse 4.90. Nunca cambiar hostname de una URL firmada.
Descarga firma900s; URLPUT de Langfuse 4.90 conserva1h fijo. CORS solo origen UI.
No hay promesa de cifrado en reposo: depende del Mac y sus respaldos.

```sh
uv run python -m scripts.seaweed_local
# Crear antes backup de configuración/PG/ClickHouse/Redis y volumen MinIO,
# validar espacio/restauración e inventario completo; detener todos escritores.
# Arrancar SOLO Seaweed adicional, sin alterar web/worker todavía:
docker compose --env-file .env.langfuse.local --env-file recordings-infra/seaweed.env \
  -f compose.langfuse.yaml -f compose.seaweed.yaml up -d seaweed
```

Preparar bucket/CORS mediante `anita.integrations.s3_archive.ensure_bucket` con
credenciales privadas propias; no lectura/listado anónimo. El montaje aislado
se prepara con `scripts.seaweed_local --directory recordings-infra/spike` y
`scripts.langfuse_local.initialize(Path('recordings-infra/spike/langfuse.env'))`;
merge de composebase+seaweed+`compose.recordings-langfuse-test.yaml`, project
`anita-recordings-spike`, UI 3001/S3 18333/MinIO 19000, volúmenes totalmente propios.
`compose.recordings-test.yaml` permite levantar solo las dos implementaciones S3.

Archivos privados de conexión para inventario/migración contienen exclusivamente
`S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` (0600, nunca imprimirlos).

```sh
uv run python -m scripts.migrar_s3 inventario --source-env ORIGEN_PRIVADO \
  --output recordings-infra/backup/inventario-origen.json
uv run python -m scripts.migrar_s3 copiar --writers-stopped \
  --source-env ORIGEN_PRIVADO --destination-env DESTINO_PRIVADO \
  --output recordings-infra/backup/copia-verificada.json
```

La copia usa API S3, paginación, streaming64KiB, temporales0600, preserva claves,
bytes, MIME/metadata/cache/tags; compara SHA256 completo de cada objeto, no ETag.
Enabled **y Suspended** versioning abortan: necesitan migración de versiones aparte.
Por defecto el CLI exige inventarios finales idénticos; no cambia endpoints ni
borra origen/destino. Una diferencia aborta el corte. `copy_verified` permite
subset verificado solo para ensayos/rollback explícitos, nunca corte silencioso.

Tras copia correcta, activar composeoverride en web/worker conservando bases,
usuarios/claves y MinIO. Verificar trazas previas, nuevo medio sintético y luego
recrear/reiniciar Seaweed/web/worker y comprobar nuevamente hashes/persistencia.
**Este documento no ejecuta ni acredita por sí solo el corte real.**

Rollback: detener escritores, invertir origen/destino, copiar/hashverificar los
objetos nuevos/cambiados y solo entonces volver a composebase. Si el origen viejo
conserva claves adicionales de respaldo, `--preserve-destination-extras` informa
explícitamente ese superset; no elimina datos. Retener MinIO y respaldo; jamás
`down -v`, recrear bases o regenerar claves de una instalación existente.

## Evidencia sintética y pruebas

```sh
HISTORY_TEST_DATABASE_URL=URL_TEST uv run python -m unittest discover -s tests -v
uv run python -m scripts.probar_grabaciones_spike storage
HISTORY_TEST_DATABASE_URL=URL_TEST uv run python -m scripts.probar_grabaciones_spike media
uv run python -m scripts.probar_grabaciones_caidas recordings-infra/spike/kill-recordings
```

Evidencias locales ignoradas `verificaciones/recordings-*`: fixtures WAV ficticios,
S3firma/CORS/Range/migración/rollback, SP-1media, SIGKILL, purga exclusiva/compartida,
Realtime+CRM simulado y suite. Prueba Realtime opcional:
`python -m scripts.probar_langfuse_audio --spike --recordings DIRECTORIO_PRIVADO
--solicitud WAV_FICTICIO --telefono WAV_FICTICIO --journal JOURNAL_PRIVADO
--resultado verificaciones/RESULTADO.json`.
El agente principal reproduce y comprueba reproductor/Messages/UI. Reproducción
sintética del navegador no equivale a aceptación humana o validación telefónica.

## Acceso temporal al origen MinIO del montaje real

MinIO existente no publica puerto host. Con escritores detenidos y respaldo ya
verificado, este override **temporal** habilita origen solo en loopback 19001;
no cambia volumen, usuario ni secreto:

```sh
docker compose --env-file .env.langfuse.local \
  -f compose.langfuse.yaml -f compose.minio-migration.yaml up -d minio
uv run python -m scripts.seaweed_local --prepare-migration
# Después de arrancar solo Seaweed adicional:
uv run python -m scripts.seaweed_local --initialize-bucket
uv run python -m scripts.migrar_s3 copiar --writers-stopped \
  --source-env recordings-infra/migration-source.env \
  --destination-env recordings-infra/migration-destination.env \
  --output recordings-infra/backup/copia-verificada.json
```

`--prepare-migration` crea archivos 0600 sin imprimir claves, no reemplaza un
archivo existente distinto. Después del corte/hash/reinicio, cerrar19001
recreando **solo MinIO** sin el override temporal:

```sh
docker compose --env-file .env.langfuse.local --env-file recordings-infra/seaweed.env \
  -f compose.langfuse.yaml -f compose.seaweed.yaml up -d minio
```

Confirmar `docker port` sin puerto19001 y conservación del volumen MinIO. Para
rollback posterior, volver a añadir el override temporal con todos los escritores
en mantenimiento, invertir conexiones y preservar escrituras nuevas antes de
restaurar endpoints. No iniciar agentes o micrófonos durante estas operaciones.

Los bloques válidos grandes del SDK se fragmentan desde memoryviews PCM antes
de enviarlos al escritor, sin copiar el frame completo. Se mide nbytes, no len
de un memoryview int16. La prueba Realtime exige RMS/actividad en ambos canales y
correlación de PCM con cada fixture, además de formato/IDs/hash; los primeros
ensayos anteriores a esta corrección no acreditan captura de voz (hallazgoR11).

## Arranque habitual después del corte

```sh
docker compose --env-file .env.langfuse.local --env-file recordings-infra/seaweed.env \
  -f compose.langfuse.yaml -f compose.seaweed.yaml up -d
```

Usar siempre ambos envfiles y overrideSeaweed tras migrar. El compose base solo
vuelve a MinIO y se conserva para rollback, no es el comando cotidiano.
`scripts.langfuse_local init/connect-agent` solo conserva/prepara credenciales
y conecta el agente; no detecta ni cambia el backend desplegado. No usar un
comando antiguo de arranque base que revierta endpoints accidentalmente.
