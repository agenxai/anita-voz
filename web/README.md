# Anita: interfaz local de salas

Adaptación MIT del starter oficial; revisión y procedencia en `PROVENANCE.md`.
Node 24, pnpm 9.15.9. Dependencias fijadas por `pnpm-lock.yaml`.

`web/.env.example` es un esquema versionado con las claves vacías. Para generar la configuración privada, ejecutar desde la raíz del agente:

```sh
uv run python -m scripts.livekit_local --prepare-web
```

El comando prepara `web/.env.local` con permisos 0600 a partir de `.env.rooms.local`, genera credenciales si todavía no existen y conserva las existentes. Para la preparación inicial de almacenamiento y transporte, seguir [el manual de salas](../docs/salas-web.md). No copiar el ejemplo vacío como credenciales operativas. Las tres claves son independientes; la clave de control coincide con Python. No copiar claves LiveKit, OpenAI, Twenty o Langfuse al navegador. El control Python debe escuchar solo en `127.0.0.1:3005` (valor por defecto de `ANITA_ROOMS_CONTROL_URL`; solo admite HTTP loopback sin ruta).

```sh
pnpm --dir web install --frozen-lockfile
pnpm --dir web lint
pnpm --dir web test
pnpm --dir web build
pnpm --dir web start
```

Abrir `http://localhost:3004`, iniciar sesión y pulsar Hablar. Solo esa acción abre micrófono. Colgar detiene pistas locales inmediatamente, desconecta y solicita el cierre de esa llamada; el servidor reconcilia un request perdido. El audio permanece pendiente hasta entrega verificada. La transcripción en vivo usa los mensajes nativos de LiveKit; una reconexión no recupera texto anterior.

La sesión firmada dura ocho horas, cookie HttpOnly/SameSite Strict en HTTP de loopback, CSRF y verificación explícita de Host/Origin. El identificador de propietario se deriva en servidor y nunca se acepta del cliente. Login limita diez contraseñas fallidas por minuto por proceso. No es un despliegue público ni un sistema de usuarios productivo.

La UI no contiene cámara, pantalla, chat de escritura, token Cloud, agente demo ni debug global. El control Python debe limitar también los grants a micrófono. No se usa el endpoint de ejemplo `/api/token` ni configuración de sala recibida del cliente. Se crea un TokenSource por llamada.

## Prueba de navegador con audio ficticio

El harness del proyecto resuelve Playwright `1.62.1` desde las dependencias locales de `web/`. Después de instalar con el lock, no depende de rutas del runtime de Codex. Usa Google Chrome instalado; en macOS el valor por defecto es `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`. En otro equipo o sistema, definir `ANITA_TEST_CHROME` con la ruta absoluta del ejecutable. No necesita descargar los browsers de Playwright.

Desde la raíz del agente:

```sh
node scripts/probar_salas_browser.mjs --check
node scripts/probar_salas_browser.mjs --self-test-reconnect
# Solo con UI 3004, control 3005 y AgentServer preparado con CRM en memoria:
node scripts/probar_salas_browser.mjs --run --mode normal --lead-silence 20
node scripts/probar_salas_browser.mjs --run --mode abort-end --calls 2 --lead-silence 20
# Definir ANITA_TEST_AGENT_PID con el PID actual del AgentServer sintético:
node scripts/probar_salas_browser.mjs --run --mode reconnect --lead-silence 20 --agent-server-pid "$ANITA_TEST_AGENT_PID"
```

`--check` no inicia navegador ni llamada. `--run` usa micrófono falso de Chrome, el fixture sintético privado `verificaciones/recordings-solicitud.wav` y salida silenciada. Lee la contraseña de `.env.rooms.local` sin imprimirla. Los reportes y capturas quedan privados e ignorados en `verificaciones/`; no imprime diálogo, cookies o JWT. Los WAV temporales con silencio inicial se eliminan al cerrar. La suite de navegador requiere un montaje local ya preparado y no forma parte de `pnpm test`, que prueba autenticación/proxy con control ficticio sin modelos ni audio.

El modo `reconnect` requiere Docker CLI, `uv`, el contenedor local `anita-livekit-server-1` y `.env.rooms-test.local` con `HISTORY_DATABASE_URL` igual a `HISTORY_TEST_DATABASE_URL`. Comprueba mediante consultas de solo lectura que la llamada de prueba es la única activa en la base aislada y en LiveKit. El operador debe reservar este transporte exclusivamente para la prueba y proporcionar el PID del AgentServer que ya preparó con CRM en memoria.

El corte pausa ese contenedor durante 12 segundos y cierra el WebSocket de señal real del navegador; afecta al transporte del navegador, del agente y de Egress. Un bloque `finally` reanuda el contenedor ante errores. No reinicia servicios ni usa `simulateScenario`. La evidencia exige detención de RTP/ICE, recuperación de señal y audio, estado visible de reconexión, los mismos IDs de llamada/job/dispatch/sala/conversación/traza/raíz/grabación/observación y Egress activo, además de procesos sin reiniciar. Después cuelga desde la UI y comprueba pista terminada en ≤2 s, llamada cerrada en ≤30 s y entrega verificada en ≤120 s. `--self-test-reconnect` comprueba el análisis de evidencia sin abrir navegador ni consultar la base.
