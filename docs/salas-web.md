# Salas web locales de Anita

El laboratorio añade transporte LiveKit propio y publicación continua del audio.
OpenAI Realtime sigue siendo remoto y tiene consumo. No incluye SIP/PSTN, servicio
público, HA ni memoria entre llamadas. El audio original y la transcripción web
pueden contener datos personales; la redacción de Langfuse no anonimiza el audio.

## Preparación y arranque

No visitar la web ni levantar estos servicios abre el micrófono. Solo **Hablar**
inicia una llamada. La aceptación humana requiere petición expresa.

1. Conservar los respaldos y volúmenes actuales. No usar `down -v` ni arrancar
   Langfuse sin el override SeaweedFS.
2. `uv run python -m scripts.livekit_local` genera claves exclusivas y privadas en
   `.env.rooms.local`, configuraciones y respaldo de la política S3 anterior en
   `livekit-infra/`. No regenera claves existentes. La nueva identidad solo opera
   sobre `anita-egress`; conserva la identidad de Langfuse.
3. Recargar Seaweed para la identidad nueva, preservando su volumen:
   `docker compose --env-file .env.langfuse.local --env-file recordings-infra/seaweed.env -f compose.langfuse.yaml -f compose.seaweed.yaml up -d seaweed`.
   Esperar su healthcheck antes de crear el bucket.
4. `uv run python -m scripts.livekit_local --initialize-bucket --prepare-web`.
   La contraseña web queda exclusivamente en los archivos privados; consultarla
   localmente sin pegarla en reportes o Git. No hay cuenta Cloud.
5. `docker compose -f compose.livekit.yaml up -d` levanta Server, Redis separado y
   Egress. Descargar también el decodificador fijado:
   `docker pull mwader/static-ffmpeg:7.1.1@sha256:11a44711684c0b9f754c047dcd64235b8b52deab251bd0e0a86f22faa160749c`.
6. En procesos separados: `uv run python -m anita.rooms.worker` y
   `ANITA_ROOMS_ENABLED=true uv run agent.py start`.
   Ambos leen `.env.local`; el modo salas carga además `.env.rooms.local`.
   La migración `002_rooms.sql` es aditiva en el PostgreSQL de historial, esquema
   `anita_rooms`. No usa Twenty ni tablas internas de Langfuse.
7. Dentro de `web/`, usar **Node24 y pnpm9.15.9** (no cambiar herramientas globales):
   `pnpm install --frozen-lockfile`, `pnpm build`, `pnpm start`.
   El lock y la licencia del starter oficial se conservan. El lanzador debe
   resolver esas versiones; `packageManager` por sí solo no corrige un pnpm11.

Abrir `http://127.0.0.1:3004`. El control privado solo escucha en127.0.0.1:3005,
el transporte en7880/7881/7882 y Langfuse en3000. Todos los puertos host están
limitados a loopback. No exponerlos como despliegue público.

## Llamada y estados

La web asigna una intención opaca; el backend emite sala, identidad y token de60s
con permiso de micrófono/recepción únicamente. Una llamada obtiene un solo claim
de job antes de crear historial o Realtime. El CID sigue naciendo en HistoryRecorder.

**Preparando** incluye conexión de pistas, Egress y saludo. La entrada se libera
después del saludo, y solo entonces se anuncia **Puede hablar**. Colgar para las
pistas locales sin esperar al backend y persiste el cierre de esa llamada.
Cerrar una sala no detiene AgentServer ni otra sala. Un corte transitorio conserva
CID; ausencia45s y límite primero de30min/100MiB WAV causan cierre supervisado.

La finalización y la entrega son independientes. `waiting_capture`,
`waiting_history`, `waiting_trace`, `normalizing`, `pending`, `verified`, `failed`
y `missing_trace` no son intercambiables. La UI muestra audio disponible solo tras
verificación de medios/observación. La transcripción web es efímera y no repone
mensajes tras reconectar. Historial mantiene su límite `capture=unknown` del SDK;
Egress no acredita recepción acústica perfecta.

Consultar `uv run python -m scripts.salas listar` o `ver CALL_ID` y
`uv run python -m scripts.grabaciones ver RECORDING_ID`. El estado técnico no
incluye argumentos CRM, JWT, rutas S3 ni enlaces firmados. La UI enlaza a la traza
local cuando existe, sin crear otra traza para el audio.

## Custodia, reintentos y cuotas

Cada v2 conserva original OGG/Opus estéreo y derivado WAV PCM16/16kHz, canal0
usuario/canal1 Anita, con hashes/proveniencia distintos. COMPLETE requiere además
objeto descargable, formato y señal de ambos canales para `finalized`; sonido
unilateral se publica como parcial. Silencio no prueba pérdida de una pista.
Un fallo original/backup sin bytes verificables nunca se declara audio completo.

Egress escribe backup privado persistente en `livekit-infra/backup/`, fuera del
temporal del job. El worker solo adopta su clave esperada y tamaño terminal,
copia atómica privada y confirma SHA256 en S3 antes de normalizar. No lee rutas
arbitrarias de eventos. Los intentos de procesamiento y de upload tienen máximos
independientes de cinco y backoff; las esperas de captura/historial/traza no
consumen intentos de upload. La espera de historial/traza queda acotada a10min
desde cierre estable; una purga del historial cancela inmediatamente la entrega.

Un publicador procesa un medio a la vez, separado de supervisores por llamada.
Leases SQL con fencing, locks de spool, tombstones y nombres deterministas del
decodificador protegen reinicios. No se promete exactamente una vez; consultar
verificación y diagnóstico después de una respuesta incierta. Reintento explícito:
`uv run python -m scripts.salas reintentar RECORDING_ID`, sin inferencia ni CRM.
La CLI antigua no procesa salas a espaldas del supervisor; conserva operación v1.

El decodificador ejecuta un contenedor efímero arm64 con512MiB duros,1CPU,
32PIDs, límite de archivo, red deshabilitada, root filesystem readonly, usuario
sin privilegios y capacidades retiradas. Solo monta original readonly y temporal
de salida precreado0600; no recibe credenciales ni Docker.sock. Hay deadline por
subproceso y por intento, salida de probe acotada y retirada por nombre opaco
tras timeout/reinicio. El host necesita acceso a Docker para operarlo.
`ANITA_ROOMS_SPOOL_BYTES=2147483648` fija una cuota compartida de **2 GiB**
entre el directorio de grabaciones (`ANITA_RECORDING_DIRECTORY`) y
`livekit-infra/backup/`. Cuenta los bytes existentes, incluidos originales,
WAV, temporales y pendientes. El margen de disco libre configurado con
`ANITA_RECORDING_MIN_FREE_BYTES` también limita la admisión.

Antes de crear la sala, despachar el agente o abrir historial/Realtime, cada
llamada requiere una reserva durable de **500 MiB (524288000 bytes)**. La admisión
serializa y descuenta las reservas de otras llamadas activas o con entrega
pendiente. Si no queda capacidad suficiente, devuelve `failed` con causa
`spool_capacity` antes de esos efectos; no borra archivos pendientes para admitir
otra llamada. Esta cuota y reserva son límites del laboratorio, no dimensionamiento
productivo ni una política de retención aprobada.

## Cancelación, purga, paro y rollback

`uv run python -m scripts.grabaciones cancelar RID` registra tombstone antes de
parar/reconciliar productor. `purgar RID` retira original/backup propios tras
comprobar terminal, coordina normalizador/uploader y usa el mantenimiento limitado
existente para medio Langfuse. Si el medio se comparte, conserva otras referencias.
Los requisitos `--writers-stopped`, `--storage-env` y mantenimiento de Langfuse
siguen vigentes; consultar `grabaciones-locales.md`. No afirmar purga remota por
una cancelación o borrado local. Los respaldos externos tienen retención separada.

Para parar despliegue, primero colgar desde web y comprobar closed/synced. Parar
web, agente y worker con SIGTERM; conservar tareas pendientes y originales. Luego
`docker compose -f compose.livekit.yaml stop`. No se usa Ctrl+C como Colgar.

Rollback aditivo: parar componentes nuevos, desactivar ANITA_ROOMS_ENABLED y usar
el comando de consola previo. No eliminar esquema/control, datos, Egress backup
ni credenciales. Langfuse/Seaweed/PG y v1 siguen presentes. No se fusionan PR4/PR6.

## Decisiones del spike y verificación

- Puertos3002/3003 estaban ocupados por procesos HyperFrames anteriores. Se
  conservaron y el laboratorio usa3004/3005; no se modificaron servicios ajenos.
- Server anuncia127.0.0.1 y candidatos internos para Docker; navegador host y
  Egress tienen rutas distintas. Egress comparte red de medios con Seaweed y usa
  alias `anita-transport-redis` para evitar resolver el Redis de Langfuse.
- Seaweed tenía volumen.max8 ocupado por el bucket previo; se aumentó a16 sin
  reemplazar volumen/keys/imagen.78objetos previos conservaron hash/metadata exactos.
- macOS rechazó cotas rlimit de memoria: se eligió decodificador Linux/cgroup.
  Intentos fallidos previos conservaron originales y no cuentan como aceptación.

`scripts.probar_salas_spike` prueba tracks sintéticos mudos hastaACTIVE, tonos
440/880, descarga primaria, formato y roles. `scripts.servir_salas_prueba start`
requiere ANITA_ALLOW_SYNTHETIC_OPENAI=true y base aislada: ejecuta PROCESS con CRM
en memoria. `scripts.probar_salas_e2e` y `scripts/probar_salas_browser.mjs` usan
fixtures ficticios, nunca dispositivos humanos. El navegador de pruebas requiere
Chrome/Playwright y flags de micrófono ficticio; no usar el navegador humano para
automatizar la aceptación. Evidencias privadas en verificaciones/livekit-infra;
el resumen versionado distingue pases, fallos y pendientes humanos.


## Recuperación del job y límites comprobados

La custodia del OGG y la normalización ocurren antes de esperar historial/root.
Tras SIGKILL, el supervisor solo usa muerte local comprobada (host y PID ausente),
o ausencia de participantes; nunca interpreta un lease vencido como muerte. Replay
del journal se limita al CID propio, conserva incertidumbre y no ejecuta CRM ni
modelo. Si el padre exacto nunca se exportó, conserva OGG/WAV y termina
`missing_trace` después de diez minutos; no reconstruye la traza. `reintentar RID`
solo rearma tareas sin tombstone/cancelación/lease activo; vuelve a comprobar el
padre original, y permite ingesta tardía sin crearla.

La matriz [salas-web-validacion.md](salas-web-validacion.md) distingue ejecuciones
reales, simuladas y pendientes. La aceptación humana y cobertura acústica no se dan por hechas. El ensayo
`uv run python -m scripts.probar_salas_senales` acredita silencio/solapamiento/corte
y republicación con dos participantes sintéticos sin modelo.
`uv run python -m scripts.probar_salas_purga` exige PostgreSQL aislado y la fuente
comercial ficticia indicada en el guion; crea dos protectores v1 con un medio
compartido real, y purga únicamente sus dos nuevas capturas v2 durante tonos
activos. Conserva todos los objetos previos y verifica hash/API/catálogo.
Los temporales de ese ensayo son canarios; primario y backup son producidos por
Egress real. No usar el ensayo sobre un historial humano ni cambiar el RID fuente
por una llamada ajena. Para repetir desde otro checkout, proporcionar conjuntamente
`ANITA_ROOMS_PURGE_SOURCE_RID` y `ANITA_ROOMS_PURGE_SOURCE_CID` de una llamada
comercial sintética propia cerrada/verified en la misma base aislada.
