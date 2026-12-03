# Piloto telefónico en VPS

El principal desplegó el stack aislado completo en el VPS, con DNS-only,
certificado público y trunk Secure creados. El número ya está asociado al nuevo trunk Secure mediante el helper con
verificación de ruta; el snapshot original se conserva. Las dos llamadas PSTN humanas consecutivas están confirmadas y verificadas;
el audio de ambas se publicó automáticamente.
La UI permanece privada mediante forwards SSH13000+19090. Los helpers no ejecutan
SSH; Traefik80/443 y SSH22 se conservan.

## Bundle privado y comprobación offline

```sh
uv run python -m scripts.telefonia_vps plan
uv run python -m scripts.telefonia_vps render --directory /ruta/privada/bundle --uid 1001 --gid 1001
uv run python -m scripts.telefonia_vps validate --directory /ruta/privada/bundle
uv run python -m scripts.telefonia_proveedor plan
```

El directorio debe estar vacío; reaplicar render conserva claves e inventario.
UID1001 es candidato compatible con `/home/egress` de la imagen fijada. Comprobar
que esté libre antes de crear `anita-voz`; nunca adoptar/modificar un usuario
ajeno. Validar arranque de Egress como ese UID/GID y lectura/escritura de backup.
Toda configuración/env renderizada es0600. No copiar DB, audio ni env completos
del Mac. `.env.telephony.local` contiene únicamente accesos externos privados;
no se carga para tests ni por el agente.

El Compose Linux es independiente: redes y volúmenes nuevos, sin MinIO ni redes
externas. Server/SIP/Egress usan host networking; Server API/RTC y webhook son
loopback. Redis transporte16379, PostgreSQL55433, UI13000 y S319090 son loopback.
Langfuse tiene su PostgreSQL/Redis propios. El worker valida exactamente
`http://localhost:19090` para medios. Mac conserva9090 y UI3000 por defecto.

## Instalación revisada en el VPS

Preparar código/lock en `/opt/anita-voz`, entorno `uv sync --frozen`, usuario y
grupo exclusivos, acceso administrativo Docker solo para el publicador. Este
privilegio es equivalente a root; ningún usuario web recibe acceso Docker.
Copiar bundle privado a `/etc/anita-voz` y crear `application.env`0600 con solo
OpenAI/Twenty seleccionados. No imprimir sus valores. El helper exige Linuxamd64,
root, rutas canónicas, UID esperado e inventario propio.

```sh
/opt/anita-voz/.venv/bin/python -m scripts.telefonia_vps apply --directory /etc/anita-voz
```

Arranca almacenes vacíos, crea/verifica buckets dedicados y servicios internos;
instala agente/publicador systemd separados. Reapply no reinicia agentes activos
ni borra volúmenes. Antes de cualquier cutover verificar migraciones, webhooks,
Egress→S3, backup→publicador con archivo terminal conocido, hash/formato/canales
y recuperación. El proxy RTC privado de admisión mantiene auto_create=false; comprobar
su recorrido real y el rechazo de JWT web revocados antes de activar el endpoint.

## Cuenta, DNS y certificado

`telefonia_proveedor snapshot` lee solo el DID exacto, su ruta/trunk/origination y
DNS del hostname; guarda respuestas privadas. `apply` crea únicamente A DNS-only
si el nombre está libre, trunk nuevo Secure sin dominio de salida y Origination
`sip:<host>:5061;transport=tls`. **No cambia el número** salvo
`--activate-number`, que exige la evidencia completa. No compra recursos ni
habilita salientes. Si la cuenta no admite Elastic, se detiene el diseño.

```sh
uv run python -m scripts.telefonia_proveedor snapshot --directory /ruta/privada/bundle
uv run python -m scripts.telefonia_proveedor apply --directory /ruta/privada/bundle
```

El número puede tener una ruta existente. La asociación TrunkSid de Twilio borra
VoiceApplicationSid; el snapshot/rollback conserva y restaura esa ruta, comprueba
drift y verifica lectura posterior. No sobrescribe SMS ni configuración ajena.

Crear `/opt/anita-voz/.acme-venv` separado con
`deploy/telefonia/acme-requirements.txt` (Certbot/pluginCloudflare5.10.0). Token
DNS restringido en `/etc/anita-voz/cloudflare.ini`0600. Emitir RSA2048 mediante
DNS-01 con certonly, hostname exacto y correoACME, usando config-dir
`/etc/anita-voz/acme`. Primero probar staging/dry-run. No usar HTTP80, claves
Traefik ni OriginCA. Copiar cadena/clave a `tls/current/` como archivos regulares
0600, comprobar hostname, clave, vigencia y confianza pública. La prueba TLS
externa ocurre después del arranque restringido, antes de asociar el número.

## ACL y activación en dos fases

Revisar rangos oficiales Twilio vigentes y escribirlos en `prerequisites.json`.
No se incluye una allowlist obsoleta en código. Registrar fecha/fuentes, inspección
y reglas Hostinger; no marcar bools por haber generado una plantilla.

```sh
/opt/anita-voz/.venv/bin/python -m scripts.telefonia_vps firewall-render --directory /etc/anita-voz
# Revisar firewall.nft: solo tabla inet anita_telefonia, jamás flush ruleset/UFW reset.
/opt/anita-voz/.venv/bin/python -m scripts.telefonia_vps firewall-apply --directory /etc/anita-voz
/opt/anita-voz/.venv/bin/python -m scripts.telefonia_vps sip-bootstrap --directory /etc/anita-voz --did +15555550100
```

Usar el DID real desde configuración privada; el ejemplo es ficticio. Bootstrap
crea trunkLiveKit con ACL+DID+SRTPREQUIRE, sin Digest para TwilioElastic, y regla
persistente. Cargar cambios del agente mediante drenado, antes de llamadas.
La tabla nft solo admite TCP5061 y UDP10000–10199 desde sus listas y bloquea
controles/5060/RTC desde fuera; no afecta22/80/443. Host networking evita depender
de reglas NAT Docker para SIP. El firewall del proveedor se comprueba aparte.

`apply --activate` arranca **solo el endpoint restringido**, después de ACL host/
proveedor y certificado válido, sin tocar DID. SIP tiene `restart:no` en Docker;
lo supervisa systemd después de `anita-firewall.service`. Reboot no debe levantar
SIP antes de aplicar ACL. Validar fallo deliberado de firewall y arranque.

Con el endpoint activo, probar handshake externo, rechazo sin TLS/SRTP/origen,
SDP/audio bidireccional y grabación. Completar la evidencia restante y solo
entonces `telefonia_proveedor apply --activate-number`. El usuario llama al DID,
cuelga, se comprueba publicación automática y repite llamada. Esto esV14–V18;
la plantilla y los mocks no los satisfacen.

## Renovación y rollback

El timer `anita-cert-renew.timer` se habilita después de staging. Certbot DNS-01
usa `cert-deploy-hook`: gatea nuevas admisiones, systemd ejecuta SIP SIGTERM,
espera hasta2100s (>máximo1800s) y nunca fuerzaSIGKILL. Si no drena, mantiene el
certificado cargado, deja gate y alerta. Solo tras salida copia la nueva pareja,
conserva `tls/previous`, inicia SIP y valida handshake antes de reabrir admisión.
Probar esta secuencia con llamada activa; no asumir hot reload.

Rollback de proveedor restaura la ruta exacta del número y borra solo el A creado
si su ID/marker/contenido no cambiaron. Conserva trunk propio para auditar; no
borra trunks ajenos. Después, `telefonia_vps rollback` se niega con llamadas
activas, drena SIP y detiene únicamente agente/publicador propios. Conserva
volúmenes, historial y grabaciones; la ACL scoped permanece protectora.
Un fallo de handshake con proceso nuevo vivo requiere rollback drenado explícito,
no reemplazar archivos esperando hot reload.

## Acceso privado

```sh
ssh -N -L 13000:127.0.0.1:13000 -L 19090:127.0.0.1:19090 root@31.97.14.13
```

Abrir `http://localhost:13000`. Son necesarios ambos forwards: UI sola no permite
reproducir URLs de audio firmadas. No publicar UI/S3 ni dirigirlas a buckets del
Mac. Retención, producción y políticas definitivas continúan pendientes.

### Sonda directa antes de asociar el número

`scripts.probar_sip_seguro` prepara una comprobación sintética independiente de
Twilio: usa el nodo SIP local ya iniciado y su configuración outbound inline,
sin crear trunk outbound persistente ni tocar la asociación del número. Requiere
un trunk remoto dedicado al DID ficticio `+15555550100`, Digest, IP de la sonda
`/32` y `media_encryption=REQUIRE`. `scripts.sip_local bootstrap --root ...
--allowed-address IP/32 --require-srtp` permite crear ese fixture con inventario
privado propio. Su agente remoto debe usar CRM en memoria; sus IDs deben incluirse
en las allowlists explícitas del proxy/agente. Revisar firewall para esa IP y
retirar el fixture por su inventario al terminar, antes del corte telefónico.

El manifest privado0600 contiene `host`, `port:5061`, `did`, `username`,
`password`, `remote_fixture_crm:"memory"`, `no_pstn_route:true`,
`source_acl_reviewed:true` y `fixture_namespace`. Ejecutar con autorización
sintética explícita, `--manifest`, `--output` privado y `--env-file` del stack
local aislado. Comprueba certificado público/hostname, rechazo de SIP plano en
5061, llamada TLS/SRTP con audio recibido y rechazo SIP explícito del intento sin
cifrado. Un timeout no acredita rechazo de SRTP. Una ejecución separada desde
origen no autorizado con `--expect-source-rejected` aporta evidencia de
inaccesibilidad; debe combinarse con una ejecución positiva contemporánea y
reglas inspeccionadas para distinguir ACL de una caída de servicio.

El primer recorrido con este helper desde SIP en Docker del Mac recibió audio
en el VPS y produjo una grabación verified, pero no recibió retorno en el Mac.
Ese límite del fixture Docker no se atribuye a producción. La sonda nativa
descrita a continuación acreditó el recorrido público TLS/SRTP. No sustituye el corte/rollback del número ni habilita esa asociación.

La ejecución desde origen excluido exige además `--positive-baseline` apuntando
al reporte positivo de menos de120segundos, con el mismo hostname e IP resuelta,
TLS verificado y llamada cifrada contestada. DNS y certificado inválido producen
fallo, nunca evidencia ACL. Aun con baseline, un rechazo/timeout de conexión debe
contrastarse con reglas y estado contemporáneo del endpoint.

Para el escenario aislado dos SIP+web en el Mac puede activarse explícitamente
`ANITA_FIXTURE_CAPACITY=3` en `scripts.servir_salas_prueba`: usa cantidad de jobs,
tres procesos preparados y las reservas de admisión del SDK, con límite tres.
La salida declara este modo; no mide capacidad productiva ni modifica la política
del agente de producción.


## Evidencia pública y cliente nativo opcional

El principal verificó Mac→VPS con `scripts.sip_tls_client`: TLS1.3 con confianza
pública/hostname, Digest y1226paquetes SRTP autenticados con PCMU no-cero,
0fallos de autenticación,1250paquetes enviados y BYE confirmado en25.121s.
El intento inmediato sin SRTP, con el mismo destino y autenticación, recibió
SIP488 explícito. La ACL se comprobó causalmente sobre la misma instancia:
quitar la regla del origen bloqueó la conexión y restaurarla la recuperó.
Esto acredita esos recorridos de red y cifrado; no una llamada PSTN ni todaV17.

```sh
uv run --with pylibsrtp==1.1.0 python -m scripts.sip_tls_client \
  --manifest /ruta/privada/fixture.json --advertise-ip IP_PUBLICA_IPV4 \
  --seconds 30 --report /ruta/privada/resultado.json
```

El manifest exige `sip.agenxai.co:5061`, DID ficticio y CRM en memoria. No usar
el número real. `--without-srtp` prueba SDP sin cifrar; comparar con el positivo
sin cambiar credenciales/ACL/destino.403, cancelación y timeout son inconclusos.
`--seconds` admite hasta180; `--ready-file` y `--stop-file` permiten coordinar el
drenado. `--audio-output` opcional guarda PCMU autenticado crudo `.ulaw`0600;
SDP, headers, claves SRTP y contraseña no se imprimen ni aparecen en reportes.
La dependencia es opcional del probe y no modifica el lock de producción.

Regresión independiente posterior:275tests en32.524s, PostgreSQL real y0skips.
El principal completó renovación staging con llamada SRTP activa mediante
`certbot renew --dry-run --no-random-sleep-on-renew --run-deploy-hooks`: observó
gate, continuidad de llamada y, después del BYE, drenado/reinicio, limpieza del
gate y TLS válido. Timer habilitado. Restart normal sin llamadas también limpió
el gate. Un firewall.nft deliberadamente inválido bloqueó el arranque SIP;
restaurarlo recuperó TLS. ID/start/restartcount de Traefik permanecieron idénticos.

Backup real: Egress con destino S3 deliberadamente inaccesible127.0.0.1:9 terminó
COMPLETE en backup; el publicador recuperó automáticamente S3 y Langfuse. Se
verificaron tamaño/hash del backup, hash S3 y hash del audio Langfuse, junto con
root/session/padre exactos. Audio: dos canales16kHz,14.18125s, energías17.1m/2.94m.

El fixture temporal fue retirado íntegramente (unidad/trunk/regla/ACL); runtime
restaurado únicamente con allowlist real. El agente de producción está registrado
y su health privado8081 responde200. `apply --activate-number` terminó con código0
y ruta verificada hacia el nuevo Secure trunk; snapshot anterior conservado.
Las dos llamadas PSTN humanas consecutivas fueron confirmadas y verificadas,
sin reiniciar los servicios.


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

Dos llamadas humanas consecutivas confirmadas y verificadas: conversación,
colgado remoto y publicación automática de audio en trazas independientes.
El agente, SIP y el publicador conservaron sus procesos. La segunda llamada
incluyó cuatro ejecuciones de herramientas con inputs y resultados visibles.
Resultados y alcance en [validación](specs/epic-telefonia-sip-cloudflare/validacion.md#cierre-de-aceptación-telefónica--2-de-diciembre-de-2026).
