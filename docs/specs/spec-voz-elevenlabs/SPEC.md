# Voz de ElevenLabs para Anita

Estado: implementada y revisada el 3 de diciembre; aceptación humana de voz pendiente.
Fecha: 3 de diciembre de 2026.
Rama: `feat/voz-elevenlabs`.
Base: `da664ca5a879be852c4fe7faae747f998909028b` — Langfuse público con audio firmado.

## Objetivo y origen

El usuario quiere una voz más natural y colombiana, ya eligió dos voces y guardó
la clave e IDs en `.env.local`. Pidió rama, spec, implementación por GPT-6.1 Sol
y revisión/pruebas independientes del principal. La clave y los IDs están
configurados y el archivo tiene permisos0600. Acceso API, muestras de ambas voces
y plugin streaming comprobados; calidad percibida pendiente de escucha humana.
No se reproducen sus valores.

Éxito técnico: Anita conversa por el transporte existente usando la voz elegida,
conserva herramientas e historial, y al colgar publica automáticamente el audio
reproducido en la misma traza Langfuse. La aceptación del acento y naturalidad
corresponde a una escucha posterior del usuario.

## Base existente

- Python, LiveKit Agents1.8.13, OpenAI Realtime directo `gpt-realtime-2.1`, voz
  `marin` y transcripción `gpt-4o-transcribe/es`.
- Ocho herramientas Twenty, historial PostgreSQL/journal y UUID por conversación.
- Salas web y llamadas entrantes Twilio→LiveKit SIP en VPS; grabación Egress,
  SeaweedFS y publicación automática en Langfuse público autenticado.
- Proyección redactada de diálogo, inputs, llamadas a herramientas y resultados.
  Sus inputs describen contexto observado; no son el contexto interno exacto
  de OpenAI. La captura acústica conserva el límite `unknown` documentado.

## Capacidades de esta entrega

### CAP1 — Selección de voz explícita y reversible

`ANITA_VOICE_PROVIDER=openai|elevenlabs`, con `openai` como default compatible.
La existencia de una clave ElevenLabs no activa el proveedor. En modo ElevenLabs
se usan `ELEVEN_API_KEY`, `ELEVENLABS_VOICE_ID` y `ELEVENLABS_MODEL`, inicialmente
`eleven_flash_v2_5`. Se conserva español como idioma de síntesis.

`ELEVENLABS_VOICE_ID_ALTERNATIVA` sirve para comparación explícita. La voz activa
siempre es `ELEVENLABS_VOICE_ID`; para cambiarla se sustituye ese valor antes de
la siguiente sesión. No hay rotación aleatoria ni cambio automático entre voces
durante una llamada. Clave ausente, selección inválida o configuración incompleta
producen errores sin secretos antes de abrir audio. OpenAI no requiere clave Eleven.

### CAP2 — Respuesta con Realtime y síntesis externa

OpenAI sigue recibiendo audio y decidiendo respuestas y herramientas. En el modo
ElevenLabs produce texto con `modalities=["text"]`; el plugin oficial ElevenLabs
lo sintetiza en streaming. Se mantienen modelo Realtime, ASR, prompt, saludo,
esquemas/reglas CRM y límites de herramientas. No se agrega STT externo ni otra
plataforma de agentes. El plugin debe ser compatible con el SDK/lock actuales;
no se actualiza todo LiveKit como efecto secundario.

La salida de voz usa las APIs públicas de LiveKit, incluyendo cancelación y
texto alineado cuando el plugin/SDK lo soporten. Se prueban interrupción antes
del primer frame y durante reproducción, cierre con síntesis pendiente y una
segunda sesión sin reiniciar el servidor. No se confunde texto generado con
audio efectivamente escuchado.

### CAP3 — Historial y Langfuse coherentes

Registrar proveedor/voz efectivos y modelo TTS, separados del modelo Realtime,
en metadata de conversación y traza. No atribuir `marin` a una sesión ElevenLabs.
Se conservan turnos de ambos lados, interrupciones, function-call IDs, argumentos,
resultados e inputs redactados. Mantener IDs, padres, tiempos y uso de inferencias
reales; ninguna síntesis TTS se presenta como generación LLM ni duplica tokens.

Los spans técnicos TTS muestran proveedor/modelo, duración y errores acotados,
en la misma conversación. Solo se permiten campos concretos en la allowlist.
Texto en Langfuse pasa por la proyección/redacción existente; no se habilita PII
nativa ni se exportan headers, respuestas de error, URLs o clave ElevenLabs.

### CAP4 — Audio y fallos

Se reutiliza la grabación del IO/track final. No crear un segundo archivo con
todo el texto sintetizado: una interrupción podría dejar allí audio no reproducido.
Egress→SeaweedFS→publicador mantiene hash, canales, CID, traza y padre.

Errores401/403, voz no accesible,429, timeout y desconexión tienen reintentos y
timeouts finitos, diagnóstico saneado y cierre controlado del job si son
definitivos. No se reejecutan escrituras CRM para recuperar voz, no se mata el
worker y no se declara entrega/captura completa si faltó audio. No se implementa
fallback automático a otra voz: la reversión administrativa selecciona OpenAI
para sesiones posteriores.

En modo ElevenLabs, el primer error TTS declarado no recuperable debe cerrar
la sesión mediante evento público; no depender del umbral genérico del SDK,
que por defecto permite varios errores definitivos antes del cierre.
Límites iniciales: conexión5s, un reintento previo al primer audio y máximo15s
sin frames de síntesis después de enviar texto. Tras audio parcial no se
reintenta el segmento. Un error de síntesis no invalida por sí solo el archivo
íntegro del audio reproducido: esa grabación puede finalizar y entregarse
`verified`, mientras el historial registra el fallo de la respuesta.

### CAP5 — Configuración y activación operables

Secretos locales ignorados; VPS usa `/etc/anita-voz/application.env`0600, con
allowlist selectiva ampliada. No copiar `.env.local` completo, secretos a Compose,
Git, inventarios, reportes o navegador. El instalador conserva la selección al
reaplicarse. Documentar comparación de ambas voces, activación y reversión.

La activación propuesta en el piloto VPS la realiza el principal tras pruebas
independientes: snapshot privado, mantenimiento/admisión coordinados existentes,
espera de llamadas y entregas activas, actualización selectiva, reinicio del
agente solo en idle y readiness antes de retirar el gate. Reversión conserva
el resto de secretos/configuración. No cambiar Twilio, DNS, SIP, Server, Egress,
Traefik, datos ni servicios ajenos para cambiar de voz.

## Límites

ElevenLabs procesa el texto de respuesta para generar audio mediante su servicio
externo; no se autoaloja su modelo. La infraestructura propia se conserva.
La preferencia por Colombia no garantiza acento regional: depende de las voces
elegidas y requiere escucha humana. No se prometen menor latencia, costo inferior,
capacidad concurrente ni calidad telefónica a partir de una muestra de escritorio.
Sin clonación nueva, UI de selección, salientes, memoria entre llamadas, cambios
comerciales del prompt, load testing, push/PR o compras automáticas.

## Documentos

- [Diseño técnico](diseno-tecnico.md).
- [Validación y aceptación](validacion.md).
- [Fuentes contrastadas](fuentes.md).
- [Plan BMAD](../epic-livekit-salas-web/plan-voz-elevenlabs.md).
