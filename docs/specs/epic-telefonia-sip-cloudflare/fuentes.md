# Fuentes contrastadas — 2 de diciembre de 2026

Consulta inicial mediante MCP LiveKit; Cloudflare mediante documentación primaria.
Se revisó también el código actual del repositorio antes de proponer reutilización.

| Fuente | Aporte y límite |
|---|---|
| [LiveKit SIP selfhost](https://docs.livekit.io/transport/self-hosting/sip-server/) | Servicio propio, Redis/Server y puertos alcanzables. No prueba compatibilidad de versiones ni red Mac. |
| [Puertos LiveKit](https://docs.livekit.io/transport/self-hosting/ports-firewall/) | Separación API/WSS, ICE, TURN, SIP y RTP. |
| [Entrada de llamadas](https://docs.livekit.io/telephony/accepting-calls/workflow-setup/) | Trunk, dispatch, participante SIP, atributos y atención del agente. |
| [Twilio: trunk y número](https://docs.livekit.io/telephony/start/providers/twilio/) | Origination URI, asociación del número existente y alternativa TwiML; requiere inspección de cuenta real. |
| [Autenticación inbound](https://docs.livekit.io/telephony/accepting-calls/inbound-trunk/) / [Twilio Voice con TwiML](https://docs.livekit.io/telephony/accepting-calls/inbound-twilio/) | Elastic no admite usuario/contraseña inbound; TwiML sí. Elegir ruta coherente con la autenticación comprobada. |
| [Dispatch](https://docs.livekit.io/telephony/accepting-calls/dispatch-rule/) | Reglas persistentes; nombres de sala pueden contener números. UUID en To requiere control del destino. |
| [Cliente de prueba oficial](https://github.com/livekit/sip/blob/main/pkg/siptest/client.go) | Dial, Digest, audio PCMU y BYE; fijar revisión antes de incorporarlo. |
| [Compose oficial](https://github.com/livekit/sip/blob/main/docker-compose.yaml) | Punto de partida; host networking y tags móviles no son contrato válido para nuestro Mac. |
| [SIP v1.22.0](https://github.com/livekit/sip/blob/v1.22.0/go.mod) | Versión fijada usada en los fixtures reales local y VPS; no acredita compatibilidad universal. |
| [TLS SIP fijado](https://github.com/livekit/sip/blob/v1.22.0/pkg/config/config.go) / [carga de certificados](https://github.com/livekit/sip/blob/v1.22.0/pkg/sip/service.go) / [señales](https://github.com/livekit/sip/blob/v1.22.0/cmd/livekit-sip/main.go) | TLS1.2, pareja cert/key cargada al inicio; no asumir recarga automática. Drenar con SIGTERM, no cortar con SIGINT. |
| [Secure Trunking LiveKit](https://docs.livekit.io/telephony/features/secure-trunking/) / [Twilio](https://www.twilio.com/docs/sip-trunking#secure-trunking) | Activar proveedor, URI TLS y REQUIRE en trunk;5061 por sí solo no demuestra SRTP. |
| [Certbot Cloudflare](https://certbot-dns-cloudflare.readthedocs.io/en/stable/) / [renovación](https://eff-certbot.readthedocs.io/en/stable/using.html#automated-renewals) | DNS-01, token DNS acotado, permisos privados y hook; probar renovación automática sin tocar Traefik. |
| [Cloudflare OriginCA](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/) | No equivale a certificado público confiable para Twilio conectando directamente. |
| [Server 1.13.11](https://github.com/livekit/livekit/blob/v1.13.11/go.mod) / [Egress 1.15.0](https://github.com/livekit/egress/blob/v1.15.0/go.mod) | Dependencias del bus/protocolos; mantener compresión desactivada y comprobar integración real. |
| [Tunnel: protocolos publicados](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/protocols/) | HTTP/HTTPS; TCP convencional requiere cliente cloudflared. No equivale a endpoint SIP/RTP público. |
| [WebSockets Cloudflare](https://developers.cloudflare.com/network/websockets/) | Compatibilidad WSS, separada del audio WebRTC. |
| [Publicación y Spectrum](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/) | Documenta Spectrum→VNet→Tunnel para TCP/UDP; no atribuir soporte universal al túnel HTTP. |
| [Spectrum por plan](https://developers.cloudflare.com/spectrum/protocols-per-plan/) | TCP/UDP custom requiere condiciones de Enterprise/add-on; sin gasto autorizado. |
| [Orígenes Spectrum](https://developers.cloudflare.com/spectrum/reference/configuration-options/) / [límites](https://developers.cloudflare.com/spectrum/reference/limitations/) | VNet con origen privado y puerto único, sin rangos; no reescritura SIP/SDP. No se ha demostrado como solución para este despliegue. |
| [Docker en Hostinger VPS](https://www.hostinger.com/support/8306612-how-to-use-the-docker-vps-template-at-hostinger/) | Docker/Compose y administración SSH de VPS; no autoriza reinstalar una máquina existente ni acredita el plan del usuario. |
| [Firewall Hostinger](https://www.hostinger.com/support/8172641-how-to-use-a-managed-vps-firewall-at-hostinger/) | Firewall del proveedor más firewall del host; protocolos TCP/UDP y rangos. Hace falta inspección de reglas reales. |

## Herramientas y cuenta

`cloudflared --version` comprobado: 2026.8.3. Consulta solo lectura de túneles:
no autenticada por falta de certificado de login. Wrangler no está en PATH;
no se instala ni se necesita para el spike SIP. El MCP de Cloudflare no aparece
entre las herramientas expuestas; la búsqueda de plugin no devolvió integración.
El principal desplegó posteriormente el stack aislado en el VPS y creó DNS-only,
certificado público y trunk Secure; el número ya está asociado al trunk nuevo
con verificación de ruta y snapshot original conservado. No se
guardan claves ni datos privados de cuenta en esta documentación. Acceso SSH
estricto y preflight originales quedan como antecedente; las evidencias vigentes
están en `validacion.md`. UI privada por forwards SSH13000+19090.

## Cliente SRTP nativo y evidencia independiente

- [pylibsrtp1.1.0 en PyPI](https://pypi.org/project/pylibsrtp/1.1.0/) y
  [API Policy/Session](https://pylibsrtp.readthedocs.io/en/latest/api.html): wrapper
  de libsrtp con políticas inbound/outbound, AES128_CM_SHA1_80 y protect/unprotect.
  Uso opcional `uv run --with pylibsrtp==1.1.0 python -m scripts.sip_tls_client`;
  no se añadió a dependencias de producción ni se implementó criptografía propia.
- Evidencia del principal: TLS1.3/Digest,1226paquetes SRTP autenticados,0fallos,
  PCMU no-cero y BYE; negativo inmediato sin SRTP con488; ACL causal al retirar y
  restaurar la regla de origen en la misma instancia. El primer probe Docker Mac
  sin retorno se conserva como límite de ese fixture, no fallo de producción.
- Regresión independiente:275tests/32.524s/0skips con PostgreSQL real.
- Renovación staging real con llamada activa: dry-run+deploy-hooks, gate observado,
  sin corte; BYE seguido de drenado/reinicio/limpieza y TLS válido. Timer habilitado.
  Restart idle y fallo de firewall/restauración probados; Traefik intacto.
- Backup real ante S3 inaccesible: Egress COMPLETE local y publicación automática
  recuperada, hashes/tamaño y correlaciones root/session/padre verificados; audio
  estéreo16kHz14.18125s. Detalle de resultados en `validacion.md`.
- Fixture temporal retirado y runtime real restituido; agente registrado/health200.
  Twilio apply de activación terminó0 y verificó la nueva ruta. Las dos llamadas PSTN humanas fueron confirmadas y verificadas; fuentes
  documentales y sondas sintéticas se mantienen como evidencias distintas.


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

La confirmación humana y la comprobación independiente de ambas llamadas
acreditan la repetición telefónica V15 del piloto. Son evidencias ejecutadas;
las fuentes documentales anteriores explican el diseño. Véanse los resultados
en [validación](validacion.md#cierre-de-aceptación-telefónica--2-de-diciembre-de-2026).
