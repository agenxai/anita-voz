# Laboratorio SIP privado

Implementación en revisión. El transporte real y la aceptación de telefonía se
reportan por separado en `docs/specs/epic-telefonia-sip-cloudflare/validacion.md`.
No iniciar el laboratorio sobre el AgentServer existente: ese proceso conserva
el código que cargó al arrancar. No reiniciarlo para probar esta feature.

SIP está apagado por defecto. `scripts.sip_local` prepara configuración privada,
trunk Digest y regla persistente; nunca compra números ni contacta proveedores.
Usa LiveKit SIP1.22.0, digest OCI
`ccca91b38e57b0565d965ee8e7db698f0d7fd1a44a4018c4cacae14eb95bed10`
(amd64 y arm64 inspeccionados en registro oficial). Imagen del cliente stdlib
Python3.13 fijada también por digest. El pin no acredita interoperabilidad.

## Aislamiento y arranque

Crear un directorio privado ignorado para el fixture y un proyecto Compose nuevo,
con Server/Redis/Egress, credenciales, puertos API/RTC/control y DB de tests
propios. `--root` selecciona exclusivamente su `.env.rooms.local`; no carga ni
sobrescribe el laboratorio anterior. `--compose` selecciona el proyecto del
cliente. El proceso de prueba del agente debe usar CRM simulado, no Twenty real.

En Docker Desktop, SIP y el cliente comparten el namespace de Server mediante
`network_mode: service:server`/`--network container:<server>`. Esto hace alcanzable
su ICE127.0.0.1. No se publican5060 ni RTP al host. Egress debe alcanzar ese mismo
namespace o un candidato ICE privado demostrado; un WebSocket sano no basta.

```sh
uv run python -m scripts.sip_local prepare --root /ruta/privada/fixture
# Arrancar únicamente el Compose aislado; SIP necesita command --config /etc/sip.yaml.
uv run python -m scripts.sip_local bootstrap --root /ruta/privada/fixture
# Cargar sip-infra/agent.env en el agente nuevo y el publicador del fixture.
uv run python -m scripts.probar_sip --root /ruta/privada/fixture \
  --compose /ruta/privada/fixture/compose.livekit.yaml --audio /ruta/voz-ficticia.wav \
  --lead-in 12 --wait 10
```

El WAV debe ser PCM16 mono/estéreo, ≤90s. El cliente remuestrea a8kHz y codifica
PCMU; el lead-in deja preparar captura/saludo y se mantiene RTP silencioso durante
la espera para finalizar VAD/ASR. Sin `--audio` envía un tono: prueba transporte,
no conversación ni comprensión. No abre micrófono/bocinas. Maneja Digest401/407,
ACK, SDP loopback, RTP y BYE; no es un softphone general ni cliente TLS/SRTP/PSTN.

La configuración web conserva `room.auto_create:false`. El spike confirmó que
el JWT SIP nativo omite roomCreate. Por eso el worker incorpora un proxy RTC
privado opcional: solo un JWT SIP firmado, vigente, con trunk/regla/callID y
roomConfig autorizados puede crear explícitamente su sala y dispatch nativos.
SIP apunta al proxy; web sigue apuntando directamente a Server. La intención de
join es durable: un JWT repetido no recrea una sala terminal. El proxy admite solo
los paths RTC del Server fijado, no APIs genéricas. Su prueba real y el rechazo
de un JWT web antiguo tras DeleteRoom deben constar antes de aceptar V1/R5.
Usar `ANITA_SIP_PROXY_PORT` único en el worker y `ANITA_SIP_JOIN_URL` alcanzable
desde el contenedor SIP; en el VPS ambos usan loopback3006.

## Admisión, cierre y datos

El adaptador exige participante SIP real vía API, trunk/regla permitidos, callID
oficial y job/dispatch/sala correlacionados. No autoriza por callerID/metadata.
Adopción, reserva y claim se confirman en una transacción antes de crear modelo,
historial o CRM. Replay nunca roba el claim ni termina la llamada del dueño.

El control privado conserva los nombres de transporte imprescindibles. Manifiesto
y metadata técnica del historial usan referencias opacas; el reporte omite
identidades SIP. El exportador OTLP ya filtra atributos nativos por allowlist.
El diálogo del historial sigue siendo privado y puede contener datos dictados.

BYE firmado registra `sip_bye`; ausencia observada por reconciliación se distingue
como `sip_participant_missing`; timeout conserva `transport_timeout`. El publicador
continúa después del job y reutiliza la máquina de estados/leases de grabaciones.
No marcar audio completo sin ambos canales ni crear raíz nueva al recuperar.

## Evidencias y limpieza

`sip-infra/` está ignorado: contiene credenciales, inventario, audioPCMU recibido,
reporte saneado y diagnóstico stderr acotado16KiB0600. No publicar headers/SDP/
PCAP, URLs firmadas, números, argumentos reales ni grabaciones humanas.

Repetir bootstrap conserva el namespace privado y reconcilia sus IDs/marker,
rechazando drift. Un create incierto se inspecciona con su intención persistida.
Cleanup elimina solo IDs propios con marker exacto y se niega si hay salas SIP.
Nunca usar `down -v`, borrar trunks ajenos ni detener servicios previos.

```sh
uv run python -m scripts.sip_local cleanup --root /ruta/privada/fixture
```

La llamada PSTN del usuario, TLS/SRTP y red externa siguen siendo pruebas distintas
del fixture. No se infieren de tono, mocks o tests unitarios.
