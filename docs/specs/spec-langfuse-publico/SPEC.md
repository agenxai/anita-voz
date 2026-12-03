# Langfuse público con autenticación

Estado: implementado, revisado y verificado por el principal en el VPS.
Acceso público HTTPS con login y medios firmados operativo.
Fecha de contexto del usuario: 2 de diciembre de 2026.

## Objetivo y autorización

El usuario pidió acceso a Langfuse desde Internet y confirmó **usuarios autorizados
con inicio de sesión**. Incluye consultar las conversaciones, inputs y resultados
de herramientas y reproducir audio existente y futuro. La prueba de capacidad
simultánea de telefonía queda para después, por instrucción expresa.

## Base observada

- Base Git: `caa640efeb6a6e9e05b86a304ce9c52054157d1e`; rama nueva
  `feat/langfuse-acceso-publico`, dependiente del piloto telefónico aún no publicado.
- Langfuse 4.90.0 en VPS, UI13000 y Seaweed S319090 en loopback. Dos llamadas
  humanas y su audio fueron validados. Se conservan usuarios, claves y datos.
- Traefik existente3.6.2 descubre Docker, `exposedbydefault=false`, puertos80/443,
  red `root_default`, resolver ACME `mytlschallenge` con TLS-ALPN. No cloudflared.
- Red privada del piloto `anita-telefonia_default`. No se cambia su nombre.
- Ambos nombres propuestos están libres según Cloudflare DNS: `langfuse.agenxai.co`
  y `langfuse-media.agenxai.co`. Inspección de solo lectura; no hay DNS nuevo.
- `AUTH_DISABLE_SIGNUP=true`. El publicador solo acepta orígenes de medios locales;
  necesita una habilitación administrativa explícita para el origen HTTPS exacto.

## Requisitos

1. **Acceso:** UI canónica `https://langfuse.agenxai.co`, login existente y registro
   público desactivado. Una visita anónima no puede consultar trazas, mensajes o
   metadatos privados. No habilitar proyectos/trazas compartidos públicamente.
2. **Audio:** endpoint `https://langfuse-media.agenxai.co`, limitado a objetos bajo
   `/langfuse/media/` y métodos GET/HEAD/PUT/OPTIONS necesarios. El almacenamiento
   valida firmas S3 temporales; sin firma válida no hay acceso. Las firmas son
   credenciales temporales portadoras, no sesiones de usuario. No listados,
   borrado, eventos, originales Egress ni otros buckets. CORS solo para la UI.
3. **TLS:** registros A DNS-only al VPS y resolver HTTPS existente; TLS-ALPN exige
   que la validación alcance443. No se cambia la configuración estática ni se
   reinicia Traefik. No se necesita Tunnel ni una cuenta AWS.
4. **Aislamiento:** un gateway propio NGINX con imagen/digest fijados y etiquetas
   Traefik propias es el único servicio agregado a `root_default` y a la red del
   piloto. Sin puertos de host nuevos ni exposición directa de Seaweed, bases,
   Redis, LiveKit o control. Sin socket Docker ni credenciales en el gateway.
5. **Persistencia:** overlay público e inventario aditivos, base Compose intacta.
   Reaplicar el instalador privado conserva el overlay. Ausencia/drift de archivos
   habilitados falla explícitamente. URLs públicas en web/worker; endpoints de
   ingesta y S3 internos continúan privados. Validación de origen HTTPS exacta,
   sin abrir destinos arbitrarios; defaults del Mac intactos.
6. **Continuidad:** antes del corte, gate propio acotado impide nuevas admisiones;
   no se interrumpen llamadas existentes y se espera a que terminen entregas.
   Solo después se recargan Langfuse web/worker y publicador. No se reinicia
   agente/Server/SIP/Egress. Un gate ajeno se respeta. En fallo, restauración
   privada verificable; nunca publicar objetos ni quitar un gate ajeno.
7. **Operación:** snapshots privados0600, DNS/inventario con propietario y namespace,
   rollback scoped sin borrar datos/usuarios/volúmenes. No logs de URLs firmadas,
   contraseñas o diálogo. Sin caché de respuestas privadas. No push/PR automático.

## Validación

- Anónimo: UI exige login; lectura privada sin sesión/APIkey rechazada; signup
  desactivado. Usuario correcto puede ver la segunda llamada ya existente.
- HTTPS válido para ambos hosts, login/cookie segura, ningún recurso del
  reproductor depende de localhost ni de forwards SSH.
- Audio antiguo: URL pública firmada, GET/Range y hash idénticos al manifiesto.
  Sin firma, firma alterada/expirada, listado o método DELETE rechazados.
- Subida nueva controlada sin datos personales: PUT firmado y publicación normal
  verificada, misma traza/padre y descarga con hash correcto.
- CORS permitido para UI, origen distinto denegado; proxy conserva Host/URI/query.
- NGINX real `-t`, merge Compose efectivo, reaplicación y drift, rollback de
  configuración y DNS propios. No inferir comportamiento de red desde mocks.
- Regresión existente con PG exclusivo. Comparar procesos/puertos/datos del
  piloto; sin llamadas humanas nuevas ni cambios de concurrencia.

## Fuentes contrastadas

- [Langfuse: almacenamiento y endpoints público/interno](https://langfuse.com/self-hosting/deployment/infrastructure/blobstorage).
- [Langfuse: autenticación](https://langfuse.com/self-hosting/security/authentication-and-sso).
- [Traefik: descubrimiento Docker](https://doc.traefik.io/traefik/v3.6/reference/routing-configuration/other-providers/docker/).
- [Traefik: ACME y TLS-ALPN](https://doc.traefik.io/traefik/v3.6/reference/install-configuration/tls/certificate-resolvers/acme/).
- [NGINX: imagen oficial](https://hub.docker.com/_/nginx).

Las fuentes describen capacidades; la publicación no se considerará validada
hasta las comprobaciones de red, autenticación y audio.
