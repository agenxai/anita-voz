# Users por origen SIP

La opción `ANITA_LANGFUSE_SIP_USER_TRACKING` está desactivada por defecto. Solo
llamadas futuras SIP autenticadas y revalidadas pueden aportar `sip.phoneNumber`.
Se admiten prefijos explícitos `+`/`00`, espacios, paréntesis y guiones; entre 7 y
15 dígitos y primer dígito distinto de cero. No se infiere país ni identidad del
abonado. Ausencia, origen oculto o dato inválido conservan atención sin usuario.
Web, consola, destino marcado, metadata, diálogo y CRM no aportan identidad.

El teléfono normalizado es la única excepción de PII de tracking en Langfuse:
`user.id` canónico OTLP, expuesto como `userId` por API. Sesión y conversación
conservan UUID propio. El filtro HTTP final descarta identidades inyectadas y usa
el registro privado por CID; counts y diagnósticos excluyen el número. No se usa
baggage ni se entrega al modelo.

Langfuse4.90.0 también refleja atributos OTLP en `metadata.attributes`. Para
conservar la excepción por campo, el exportador genera después de la allowlist
un `langfuse.observation.metadata` propio con `attributes` técnicos saneados,
valores string y sin user.id/aliases, IO o prefijos de metadata. Nunca acepta
ese blob del span entrante. El publicador de audio conserva su metadata técnica
y fija `attributes:{}` para suprimir el mismo reflejo. `user.id` sigue siendo
canónico y las métricas OTLP numéricas conservan sus tipos. Se conservan redacción y ocho herramientas.

Audio, reintentos y retirada consultan su raíz validada inmediatamente antes de
publicar, verifican el usuario esperado y mantienen el valor solo en memoria.
Manifiestos, tablas, journal y backups no añaden campos de teléfono. Una raíz
legacy sin usuario conserva esa ausencia. La retirada de audio no borra Users.

## Operación

La instalación de código debe realizarse bajo gate propio y después de idle,
con código revisado y legible como `anita-voz`, conservando una copia reversible
de los archivos reemplazados. El orquestador puede usar `maintenance`, `wait_idle`
y `transition` en el mismo bloqueo para coordinar instalación y restauración;
los comandos siguientes sirven cuando el código revisado ya está instalado. No copiar entornos completos ni cambiar
permisos de secretos. En el VPS canónico:

```sh
uv run python -m scripts.langfuse_users_vps enable
uv run python -m scripts.langfuse_users_vps disable
uv run python -m scripts.langfuse_users_vps rollback --snapshot /etc/anita-voz/langfuse-users/before-ID.json
```

El helper verifica host, unidades y propiedad de regla, toma el coordinador,
espera idle y genera snapshot0600 dentro del bloqueo. Cambia exclusivamente
`hide_phone_number` de la regla existente, flag en runtime e inventario; conserva
trunk, cifrado, configuración y prefijo aleatorio. Recarga agente y publicador,
comprueba imports como servicio, registro del worker, health y control/proxy.
Reapply del instalador respeta el estado guardado. Rollback restaura el estado
previo de tracking; no retrocede código instalado ni borra usuarios existentes.
Ante fallo intenta restaurar regla/flag y readiness. Una recuperación incierta
conserva el gate propio: inspeccionar antes de retirarlo; nunca quitar gate ajeno.

Con tracking activo, `hide_phone_number=false`: LiveKit puede incluir caller ID
en nombres/identidades y logs internos del transporte privado. La excepción
única por campo corresponde a la salida Langfuse de la aplicación; no promete
anonimato del transporte. No publicar trazas ni abrir bases por esta función.

## Evidencia y límites

Pruebas ficticias en `tests/test_langfuse_users.py`: normalización, rechazo de
origen ajeno, aislamiento entre CIDs, agrupación estable, payload OTLP completo,
counts sin teléfono, verificador de audio y propiedad/coherencia operativa.
El principal completó API/UI, dos llamadas SIP sintéticas con audio automático y
reinicio de publicador de fixture, transición/reapply/rollback del VPS y dos
llamadas humanas PSTN del mismo origen agrupadas bajo un único usuario. Véase la
[validación](specs/spec-langfuse-users-telefono/validacion.md).
No backfill, memoria, CRM automático por
caller ID, telefonía nueva ni carga.
