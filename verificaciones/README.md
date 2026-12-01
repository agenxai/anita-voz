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
