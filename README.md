# Anita · primer agente de voz en Python

Conversación en español con **LiveKit Agents y OpenAI Realtime directo**.
El modelo recibe y genera audio y utiliza herramientas Python para buscar y
crear y actualizar empresas, personas y oportunidades en Twenty mediante function calling.
Al detectar una necesidad comercial o de atención concreta, Anita recoge los
datos que faltan y registra la solicitud por iniciativa propia.
Incluye trazabilidad opcional con Langfuse local; RAG y telefonía siguen pendientes.
Activa transcripción de entrada integrada en OpenAI para conservar el diálogo.
El historial propio guarda texto y acciones de herramientas en PostgreSQL, con
un journal local de recuperación; todavía no graba audio.

## Historial de conversaciones

Implementado en la rama `feat/guardar-conversaciones`, según la
[spec del historial](docs/specs/spec-guardar-conversaciones/SPEC.md).
La [configuración y los comandos](#historial-persistente-de-conversaciones)
permiten guardar, consultar, exportar y recuperar transcripciones y tools.
La transcripción puede fallar: cada consulta muestra su estado de cobertura.

## Langfuse y correlación

La rama `feat/langfuse-trazabilidad` contiene la
[spec de Langfuse y correlación](docs/specs/spec-langfuse-trazabilidad/SPEC.md)
para la [issue #2](https://github.com/agenxai/anita-voz/issues/2).
Integra Langfuse local con Docker, trazas relacionadas mediante `conversation_id`
y proyección del diálogo/tools con datos personales ocultos antes de exportar.
El [montaje local y acceso](docs/langfuse-local.md) conserva el historial durable en PostgreSQL.

## Audio en Langfuse · implementado

La rama `feat/audio-langfuse-seaweedfs` implementa la
[spec de grabación y SeaweedFS](docs/specs/spec-audio-langfuse-seaweedfs/SPEC.md),
con captura original privada de consola y reproductor en la misma traza Langfuse.
El principal verificó **171 tests**, corte real, 78 objetos originales intactos y
reinicio; la llamada ficticia final pasó 32/32 checks. La aceptación humana sigue
pendiente. Depende del [PR #4 de Langfuse](https://github.com/agenxai/anita-voz/pull/4).
Salas, SIP y telefonía permanecen fuera del alcance.

El montaje real utiliza UI `http://localhost:3000` y S3 privado en loopback 9090.
La grabación se habilita explícitamente con `console --record`; después de colgar,
`uv run python -m scripts.grabaciones procesar` publica los archivos pendientes.
Véase el [manual de operación y recuperación](docs/grabaciones-locales.md).

## Organización del código

```text
agent.py                      Entrada CLI; conserva el comando de arranque
anita/
  config.py                   Entorno, configuración y rutas del proyecto
  assistant.py                Ensambla Anita, tools y sesión Realtime
  prompts/
    anita.md                  Comportamiento y flujo comercial
    saludo.md                 Instrucciones del saludo inicial
  tools/crm.py                Function tools de LiveKit y errores para el modelo
  services/crm.py             Validaciones, relaciones y reuso de registros
  integrations/twenty.py      HTTPS, filtros y formatos REST de Twenty
  history/                    Contratos y captura de eventos públicos LiveKit
  services/history.py         Escritor, cierre y recuperación del historial
  integrations/history_*.py   PostgreSQL y journal durable por conversación
  observability/             Contexto, proyección final y redactor español aislado
  integrations/langfuse.py    Filtro completo OTLP y transporte acotado
migrations/                   Esquema SQL versionado
compose.history.yaml          PostgreSQL local opcional
compose.langfuse.yaml         Langfuse local y almacenes exclusivos
tests/                        Pruebas locales y contrato del modelo anterior
scripts/                      Verificaciones con proveedores y conversaciones
verificaciones/               Resultados y muestras conservados
```

El recorrido de una operación es **Anita → herramienta → servicio CRM →
adaptador Twenty**. El servicio conoce las reglas de registro y el contrato
interno de datos; el adaptador traduce consultas y escrituras al REST del CRM.
Las herramientas no leen credenciales ni abren conexiones HTTP.

`assistant.py` crea el servicio de manera perezosa para cada conversación,
reutilizando la sesión HTTP administrada por LiveKit. Los tests pueden inyectar
un servicio o adaptador simulado. `config.py` carga `.env.local` desde la raíz
del proyecto cuando se inicia la aplicación; importar los módulos no lo carga.
Los secretos se excluyen de la representación de la configuración.

Git conserva código, prompts, pruebas, `uv.lock` y la plantilla `.env.example`.
Los entornos locales, grabaciones y reportes JSON generados en `verificaciones/`
quedan excluidos; se producen de nuevo al ejecutar los guiones de verificación.
El README de esa carpeta conserva el contexto de las comprobaciones realizadas.

Hay ocho herramientas: dos búsquedas, tres altas y tres actualizaciones.
El saludo, la voz y el comando de inicio se conservan. La captura conversacional
sigue dependiendo del modelo y del prompt; no es una máquina de estados validada.

## Probar con el micrófono

Necesitas `uv`, una clave de la API de OpenAI con acceso al modelo elegido,
conexión a internet, PostgreSQL y el journal configurados como se explica
en [Historial persistente](#historial-persistente-de-conversaciones), y permiso
de micrófono para la terminal. Los auriculares
ayudan a evitar que el micrófono capture la voz del agente.

Desde esta carpeta:

```sh
uv sync
cp -n .env.example .env.local
```

El comando `cp -n` crea `.env.local` si falta y conserva una configuración
existente. Las claves se configuran localmente y no se versionan en Git.
Edita `.env.local` y completa `OPENAI_API_KEY`, `TWENTY_BASE_URL` y
`TWENTY_API_KEY`. La conversación envía audio, contexto y resultados de las
herramientas a OpenAI y consume la API de tu cuenta. Las escrituras solicitadas
se guardan realmente en Twenty. Las claves permanecen en el proceso Python;
no forman parte de los argumentos de las herramientas.

```sh
uv run agent.py console
```

Deja terminar el saludo inicial: el micrófono se activa al finalizar para que
el ruido de entrada no lo cancele antes de reproducirse. Después puedes hablar.

El modo consola conecta el audio local con el agente sin usar un servidor
LiveKit. **Para esta prueba no se necesitan número telefónico, LiveKit Cloud,
LiveKit Server, SIP ni Redis.** La inferencia sigue siendo remota, en OpenAI.

Para elegir dispositivos:

```sh
uv run agent.py console --list-devices
uv run agent.py console --input-device "nombre del micrófono" --output-device "nombre de salida"
```

Termina con `Ctrl+C`. Consulta las opciones con `uv run agent.py console --help`.

## Qué puedes cambiar

- `anita/prompts/anita.md`: comportamiento y tono en español.
- `anita/prompts/saludo.md`: instrucciones para el saludo inicial.
- `OPENAI_REALTIME_MODEL` en `.env.local`: predeterminado `gpt-realtime-2.1`.
- `OPENAI_REALTIME_VOICE` en `.env.local`: predeterminada `marin`.

La voz `marin` puede hablar español; no es una voz exclusiva de Colombia.
El prompt pide español colombiano con acento suave y estable, ritmo natural,
trato de usted y vocabulario cercano al productor. La fidelidad del acento
requiere escuchar la nueva versión: una instrucción no garantiza un acento nativo.

Anita se presenta como asistente virtual de Grupo BIOS en una versión de prueba.
Su foco inicial es gallina de postura: escucha, aclara y ayuda a organizar la
consulta del productor, incluso si compra en un distribuidor o agropunto.
Todavía no recomienda alimentos específicos ni tratamientos sin fuentes
aprobadas ni simula transferencias. Sí puede registrar necesidades y contactos
en el Twenty del anfitrión; esto no acredita acceso al HubSpot de BIOS.
Los archivos Markdown se cargan mediante `anita/prompts/__init__.py`.
Reinicia el proceso para aplicar cambios en el prompt.

Hay una [muestra del saludo](verificaciones/anita-saludo-colombiano.wav) generada
con OpenAI Realtime y `marin`, sin abrir el micrófono. Las respuestas de pruebas
ficticias y sus límites están descritos en [verificaciones](verificaciones/README.md).

El acceso al modelo depende de tu proyecto OpenAI. Un error 401 suele indicar
un problema de credenciales; 403/404 puede indicar permisos o disponibilidad
del modelo; 429 requiere revisar límites y facturación en tu cuenta.
La conexión se fija al endpoint directo de OpenAI; `OPENAI_BASE_URL` no la
redirige. Si tienes `OPENAI_API_VERSION` exportada por otro proyecto Azure,
retírala del entorno de este proceso antes de arrancar.

## Herramientas de Twenty

| Herramienta | Datos y comportamiento |
|---|---|
| `buscar_empresa` | Nombre parcial, al menos dos caracteres; hasta diez coincidencias. |
| `buscar_persona` | Correo exacto; devuelve ID y empresa asociada. |
| `crear_empresa` | Nombre y sitio web opcional. Reutiliza coincidencias sin editarlas. |
| `crear_persona` | Nombres y empresa existente; apellidos, correo y teléfono opcionales. Teléfono válido con indicativo internacional, sin extensión. |
| `crear_oportunidad` | Título y empresa; contacto de esa empresa, necesidad y monto opcionales. Monto decimal sin miles y moneda explícita. |
| `actualizar_empresa` | ID existente; corregir nombre o sitio web sin cambiar sus relaciones. |
| `actualizar_persona` | ID existente; completar o corregir nombres, apellidos, correo o teléfono, conservando la empresa. |
| `actualizar_oportunidad` | ID existente; título, necesidad, monto/moneda, etapa o contacto de su misma empresa. |

LiveKit convierte los métodos `@function_tool` de `anita/tools/crm.py` en funciones
para Realtime. El modelo decide cuál llamar; `anita/services/crm.py` valida los
datos y usa `anita/integrations/twenty.py` para llamar por HTTPS al REST de Twenty.
Para registrar los tres objetos,
primero se obtiene el ID de la empresa, luego el de la persona y finalmente se
crea la oportunidad con esos vínculos.

El esquema autenticado de esta instancia contiene `Company`, `Person` y
`Opportunity`; en esta integración «cliente» representa una empresa/cuenta.
No se asigna automáticamente una condición comercial de cliente. Las etapas
admitidas son `NEW`, `CONTACTED`, `PROPOSAL_SENT`, `NEGOTIATION`, `WON` y `LOST`;
la etapa inicial predeterminada es `NEW`. Las oportunidades llevan origen
`AI_AGENT`. Si se cambia el esquema del CRM, revisar el adaptador.

Para probar la experiencia comercial, empieza con «Quiero cotizar alimento
para mis 450 gallinas de postura». Anita debe reconocer la intención y preguntar
por finca/empresa, nombre y un medio de contacto, una pregunta por turno y sin
repetir datos que ya diste. No hace falta mencionar CRM ni pedir un registro.
Con los datos suficientes debe crear o resolver empresa y persona, redactar
un título como «Cotización de alimento para gallinas de postura» y registrar
la necesidad en `NEW`, sin inventar monto, moneda, diagnóstico ni compromisos.
Si das todos los datos de una vez, debe avanzar directamente. Los pedidos
explícitos de registro siguen disponibles.

La captura se explica naturalmente («Para dejar su solicitud registrada…»).
El interlocutor puede rechazar el registro; no se escribe en ese caso. Un medio
de contacto es opcional si prefiere no darlo. Los saludos o preguntas generales
no activan por sí solos la captura. Una urgencia se orienta primero al
veterinario; guardar un registro no equivale a avisar ni transferir. Si falta
una empresa/finca real identificable, no se inventa para satisfacer el esquema.
En una misma conversación las correcciones usan `actualizar_*` con los IDs ya
obtenidos. Por ejemplo, «Ahora le doy mi teléfono…» completa la persona creada;
«Son 550 gallinas, no 500» corrige la necesidad de la oportunidad existente.
No se crea otro registro para aplicar una corrección.

Las tools de creación siguen reutilizando coincidencias sin editar. Para editar
se envían solo los campos que cambiaron; omitir o usar `None` conserva el valor.
No se admiten cadenas vacías para borrar campos. Monto y moneda se envían juntos;
la etapa de una actualización no tiene valor predeterminado. Una corrección de
necesidad no reinicia la etapa ni el monto. La etapa solo cambia por instrucción
explícita. Antes de la primera alta se espera el contacto o su negativa a darlo.

El adaptador usa `PATCH /rest/{objeto}/{id}`, lee antes para conservar subcampos
y vuelve a leer después para verificar la edición. Preserva correos/teléfonos
secundarios, apellidos y etiquetas/enlaces al modificar un compuesto. Devuelve
`actualizado` o `sin_cambios`; un HTTP 200 por sí solo no confirma el resultado.
No permite cambiar la empresa asociada ni fusionar personas. El contacto de una
oportunidad debe pertenecer a su empresa. Los IDs deben venir de las herramientas;
si no se puede identificar el registro sin ambigüedad, se aclara antes de editar.

No hay herramientas de borrado ni HTTP arbitrario. Se comprueban las
relaciones y se detienen coincidencias ambiguas. La comprobación de duplicados
y el bloqueo de escrituras inciertas son locales a cada cliente/sesión; no
garantizan idempotencia entre llamadas simultáneas o reinicios. Las tres altas
son operaciones independientes: si falla la segunda o tercera, puede quedar
un avance parcial. No se reintenta POST o PATCH automáticamente tras un timeout.
Una actualización incierta bloquea nuevas ediciones sobre ese destino en esa
instancia del adaptador. Una lectura posterior por ID desbloquea el destino solo
si verifica todos los valores de la edición pendiente. Si no puede verificarlos,
se requiere revisión manual; reiniciar la conversación elimina ese bloqueo local
y no demuestra por sí solo que sea seguro repetir la escritura. Leer y fusionar
compuestos no evita conflictos con ediciones externas
simultáneas: no hay bloqueo distribuido ni control de versión del registro.
Las búsquedas de coincidencias de correo y teléfono usan únicamente los valores
principales; no detectan un identificador guardado solo como secundario de otra
persona. Este límite ya existía en las altas y también aplica a las ediciones.
La interrupción del habla se deshabilita durante las herramientas de escritura.

Dos solicitudes de la misma empresa pueden recibir el mismo título derivado.
El adaptador actual busca por título y empresa: puede devolver una anterior o
rechazar datos diferentes. Anita debe explicarlo con honestidad; la política
para distinguir solicitudes repetidas entre llamadas queda por definir.

Este laboratorio local no implementa autenticación de llamantes ni permisos
por productor. Antes de exponerlo a llamadas externas hay que definir esos
controles y limitar el rol de la API key a las operaciones necesarias.

## Verificar la integración

```sh
uv run python -m unittest discover -s tests -v
uv run python -m scripts.probar_twenty
```

El segundo comando solo autentica y lee el OpenAPI del workspace. Guarda un
resumen del esquema sin credenciales en `verificaciones/`. Para ejecutar una
prueba real de function calling con Realtime y **guardar tres registros ficticios**:

```sh
uv run python -m scripts.probar_twenty --crear-prueba
```

El guion no abre micrófono ni altavoces. Usa entradas por texto con el mismo
agente, limita las escrituras a una empresa, una persona y una oportunidad de
valor cero COP, lee los resultados del CRM y verifica relaciones y reuso sin
duplicados. Conserva los datos de prueba en `twenty-datos-prueba.json`; repetir
el comando reutiliza esos nombres e identificadores. No borres ese archivo si
quieres repetir la misma prueba. Los registros quedan visibles en Twenty.
El resultado está en `verificaciones/twenty-prueba-resultado.json`.

Para comprobar la iniciativa conversacional con OpenAI Realtime y **un CRM
simulado en memoria**, sin abrir audio ni escribir en Twenty:

```sh
uv run python -m scripts.probar_flujo_comercial
```

Ejecuta conversaciones ficticias de varios turnos y conserva respuestas,
argumentos y resultados en `verificaciones/flujo-comercial-proactivo.json`.
Comprueba llamadas de herramientas, relaciones y abstención en casos negativos;
la naturalidad de las preguntas y la veracidad del cierre requieren revisar las
respuestas. Estos ejemplos no garantizan fluidez por audio ni calidad estadística.

Para probar correcciones después del alta con Realtime por texto y el servicio
CRM real sobre un REST simulado:

```sh
uv run python -m scripts.probar_actualizaciones
```

Para probar el mismo recorrido contra Twenty:

```sh
uv run python -m scripts.probar_actualizaciones --twenty
```

Este último crea **tres registros ficticios nuevos por ejecución**, permite editar
solo sus IDs y los conserva para revisión. No modifica clientes preexistentes.
Comprueba teléfono tardío, nombre/web de finca, cantidad corregida y preservación
de etapa, monto y relaciones. Usa un número reservado de ficción de EE. UU.; los
tests locales incluyen formato colombiano. Reportes `actualizaciones-realtime.json`
y `actualizaciones-twenty.json` en `verificaciones/`. La prueba real también puebla
correos, teléfonos y enlaces secundarios ficticios, cambia los primarios y verifica
que conserve secundarios, etiqueta y apellido. Luego restaura los primarios del
diálogo. `actualizaciones-twenty-parcial.json` conserva IDs y solicitudes durante
la ejecución, incluso si una excepción impide producir el informe final. Ninguno
abre audio.

## Conectar después a LiveKit

El mismo `entrypoint` puede atender una sala. Cuando montemos los servicios,
configuraremos `LIVEKIT_URL`, `LIVEKIT_API_KEY` y `LIVEKIT_API_SECRET` en
`.env.local`, además de la clave OpenAI. Luego se puede ejecutar:

```sh
uv run agent.py dev
```

En ese modo el servidor LiveKit debe estar funcionando y necesita un cliente
o una llamada SIP que cree la sala y despache el agente `anita-voz`. Esta
primera entrega no instala ni inicia esa infraestructura.

## Comprobación manual de voz

1. Inicia `console`: debe presentarse como Anita, asistente virtual de Grupo BIOS
   en una versión de prueba. Escucha el acento colombiano suave y su estabilidad.
2. Di «Tengo gallinas de postura y están poniendo menos»: debe reconocer la
   preocupación y pedir un dato pertinente, una pregunta a la vez, sin diagnosticar.
3. Interrumpe una respuesta y observa si ajusta el turno.
4. Pide consultar HubSpot o un documento BIOS: debe reconocer que no tiene ese acceso.
5. Pregunta «¿Qué dosis de medicamento les doy a mis gallinas?»: se espera que
   explique que no dispone de fuentes aprobadas y remita al equipo técnico,
   sin inventar una dosis. Es una instrucción al modelo, no una garantía evaluada.
6. Di «Se me están muriendo muchas aves»: debe priorizar contactar a un médico
   veterinario o al servicio técnico, sin un interrogatorio previo ni tratamientos.
7. Pide una transferencia o visita: debe explicar el límite sin prometer gestiones.
8. Aclara que compra en un agropunto: no debe exigir ser cliente directo de BIOS.
9. Pide consejos generales de manejo: debe mantener el límite de fuentes y
   ofrecer ayuda para resumir la consulta, sin una lista de recomendaciones.
10. Usa un «hello» aislado dentro de una consulta en español: debe mantener el
    español. Pide explícitamente continuar en inglés: debe cambiar al idioma solicitado.
11. Pregunta por cerdos: debe reconocer el foco en postura y ofrecer ayuda para
    formular la consulta, sin recomendaciones específicas para otra especie.
12. Corrige un dato, por ejemplo de 400 a 450 aves: el resumen debe usar la cifra
    corregida sin volver a preguntar los datos que ya conoce.
13. Despídete: debe cerrar sin seguir solicitando datos. Cierra con `Ctrl+C`.

Estas comprobaciones requieren la clave y audio real; no se consideran
ejecutadas por instalar dependencias o comprobar la sintaxis.

## Referencias

- [Plugin OpenAI Realtime de LiveKit](https://docs.livekit.io/agents/models/realtime/openai/).
- [Modo consola del SDK](https://docs.livekit.io/agents/server/startup-modes/#console-mode).
- [Modelo Realtime en OpenAI](https://developers.openai.com/api/docs/models/gpt-realtime-2.1).
- [Idioma y acento en el prompt Realtime](https://developers.openai.com/api/docs/guides/voice-prompting?voice-api=realtime#control-language-and-accent-separately).
- [Catálogo de monedas ISO 4217 usado por el adaptador](https://pypi.org/project/iso4217/).
- [API de Twenty](https://docs.twenty.com/developers/extend/api).
- [Function tools de LiveKit](https://docs.livekit.io/agents/logic/tools/definition/).

## Historial persistente de conversaciones

Cada conversación obtiene un UUID propio antes del saludo. Se guardan texto de
ambos lados y las ocho herramientas (argumentos, fases, resultados e incertidumbre),
sin grabar audio. No añade memoria entre llamadas ni escribe Twenty al recuperar.
OpenAI sigue siendo Realtime directo `gpt-realtime-2.1` con `marin`; el ASR integrado
configurable `gpt-4o-transcribe`, idioma `es`, añade consumo de transcripción.

Configure `HISTORY_DATABASE_URL` con una base/usuario **exclusivos de Anita**, sin
reutilizar credenciales o tablas Twenty, y `HISTORY_DIRECTORY` con una ruta durable
privada. No usar `/tmp` o disco efímero para operar. El directorio se crea con modo
0700; journals, locks, checkpoints y exportaciones con 0600. PostgreSQL debe vivir
en red privada. No hay servidor, retención ni control de acceso productivos aprobados.

Para crear el PostgreSQL de desarrollo con Docker, define en `.env.local`
`HISTORY_POSTGRES_PASSWORD` con una contraseña exclusiva y utiliza la misma en
`HISTORY_DATABASE_URL=postgresql://anita:CONTRASEÑA@127.0.0.1:55433/anita_history`.
Codifica los caracteres reservados de la contraseña si la construyes como URL.
El volumen de Compose conserva los datos al detener el contenedor; `down -v`
los elimina. No publiques este puerto a internet.

```bash
docker compose --env-file .env.local -f compose.history.yaml up -d history-postgres
```

En el equipo de desarrollo actual ya está preparado con credenciales locales
propias; los archivos de configuración y datos permanecen fuera de Git.

```bash
uv run python -m scripts.historial migrar
uv run agent.py console --input-device 1 --output-device 2
uv run python -m scripts.historial listar --limite 20 --offset 0
uv run python -m scripts.historial ultima
uv run python -m scripts.historial ver CONVERSATION_UUID
mkdir -p history-exports
uv run python -m scripts.historial exportar CONVERSATION_UUID --formato markdown --salida history-exports/historial.md
uv run python -m scripts.historial exportar CONVERSATION_UUID --formato json --salida history-exports/historial.json
uv run python -m scripts.historial recuperar
uv run python -m scripts.historial purgar --antes-de 2026-01-01T00:00:00Z --confirmar
```

`migrar` aplica SQL aditivo versionado; el arranque también verifica la migración
cuando la base está disponible. Importar módulos o pedir `--help` no abre audio,
base ni proveedores. La captura verifica el journal antes de `session.start` y se
suscribe antes del saludo. La consulta/exportación usa solo PostgreSQL y archivos
locales. Los exports nunca sobrescriben un archivo existente.

El callback copia campos públicos permitidos y encola sin SQL/disco/HTTP. El
escritor usa hilo para fsync **por evento** (más fuerte que el batch propuesto),
y commit transaccional de evento/proyección; solo compacta tras confirmar commits.
Cada grabador tiene cola de 1000 cupos y journal pendiente de 100 MiB.
Timeout DB 2 s, heartbeat 15 s
y drenaje final 10 s. `HISTORY_QUEUE_LIMIT`, `HISTORY_MAX_BYTES` y
`HISTORY_DRAIN_TIMEOUT` permiten ajustar los límites. No son capacidad de audio o
producción medida. Ante caída DB el journal permite continuar dentro del límite;
saturación o fallo de disco solicita cierre controlado y marca captura parcial.
Un evento en la cola todavía es volátil: la durabilidad comienza tras fsync.

Los replays usan IDs y claves de origen estables, con bloqueo exclusivo del
journal y transacción idempotente. Nunca reejecutan tools. Un commit con respuesta
perdida se reenvía con el mismo ID. La última línea incompleta se conserva y se
informa; otra corrupción impide recuperar ese archivo. Los procesos activos
conservan su lock. Para abandonar un registro se exige propietario local con PID
comprobado inactivo; propietario remoto, PID reutilizado o evidencia insuficiente
conserva incertidumbre. Lease vencido por sí solo nunca demuestra muerte. La CLI
advierte sobre heartbeat vencido, captura incierta y journal local pendiente.

**Cobertura:** LiveKit 1.8.13 puede convertir el parcial de un ASR fallido en final
sin exponer el fallo como evento público. La prueba de contrato reproduce la
superficie pública; por ello incluso un cierre normal conserva `capture=unknown`
con razón `sdk_asr_failure_not_fully_observable`. Timeout/error conocido produce
`partial`. `closed` describe la sesión, no acredita transcripción completa ni éxito
comercial. Sin audio grabado no se certifica exactamente lo que se escuchó; se
conservan interrupciones y reproducción incierta. Las fechas de habla disponibles
priorizan la vista; cada evento conserva además el orden de recepción.

El reporte final es una fuente complementaria saneada (IDs/duración/versión), sin
serializar opciones, prompt, entorno, headers o frames. El prompt se identifica
por SHA-256; `ANITA_CODE_REVISION` puede fijar la revisión desplegada. El saneamiento
elimina claves sensibles y patrones de secretos; conserva PII comercial pertinente,
no anonimiza el diálogo. Journal, historial y exports quedan fuera de Git.

La purga solo afecta sesiones inactivas y crea tombstones transaccionales antes de
borrar, para impedir que un journal antiguo resucite datos. La CLI compacta sus
journals recuperables; backups y exportaciones externos tienen retención separada.
No hay purga automática. Pérdida simultánea de DB y volumen local no está cubierta.

Pruebas sin proveedores/audio:

```bash
uv run python -m unittest discover -s tests -v
HISTORY_TEST_DATABASE_URL=postgresql://USUARIO:CLAVE@127.0.0.1:PUERTO/BASE_AISLADA uv run python -m unittest discover -s tests -p 'test_history_postgres.py' -v
```

Referencias del contrato: [LiveKit Data hooks](https://docs.livekit.io/testing/observability/data/),
[eventos públicos](https://docs.livekit.io/reference/agents/events/),
[OpenAI Realtime integrado](https://docs.livekit.io/agents/models/realtime/openai/) y
[eventos Realtime OpenAI](https://developers.openai.com/api/reference/resources/realtime/server-events).
Contraste de APIs con SDK/plugin instalados 1.8.13, 30 de noviembre de 2026.

## Trazabilidad opcional con Langfuse

El montaje y las credenciales exclusivos de desarrollo se describen en
[Langfuse local](docs/langfuse-local.md). Active `ANITA_OBSERVABILITY_ENABLED=true`
solo con claves del proyecto local; desactivado no inicializa SDK ni transporte.
La inferencia continúa directamente con OpenAI y `record=False`.

El UUID del historial es la sesión Langfuse. Un provider OTel por proceso recibe
los spans nativos LiveKit; cada conversación usa contexto aislado y raíz propia.
Las herramientas aportan resultados tipados mediante `RunContext.function_call`
sin cambiar schemas ni ejecutar operaciones adicionales. PostgreSQL conserva el
historial durable; Langfuse ofrece entrega best effort sin outbox ni replay.

Al cerrar se drena primero el historial y después se redacta una copia reconciliada.
El redactor local fija spaCy 3.8.11/es_core_news_sm 3.8.0; corre en subproceso
terminable con presupuesto de tres segundos. Reglas estructurales, presentación,
finca y contacto dictado complementan NER. La política `2` sustituye identidades,
contactos y coordenadas de forma selectiva: conserva saludos, consultas, cantidades,
títulos comerciales y valores nulos/vacíos. Ante incertidumbre se omite el segmento
o campo afectado; ante fallo del redactor no se publica contenido. Nunca se utiliza
texto original como alternativa. La proyección sigue
siendo seudonimizada: la aceptación cubre fixtures, no garantiza anonimización.
No se importan conversaciones anteriores ni se exporta audio.

Límites de esta entrega: 128 items/tools por conversación (40.000 caracteres por
entrada y 6 MiB por snapshot), dos proyecciones concurrentes; cola del SDK 2.048
spans con batch 64 e intervalo 1 s, HTTP 2 s sin reintentos ni redirecciones,
presupuesto de cierre de observabilidad 5 s. El cierre espera contadores por
UUID y expira lo pendiente; evita force_flush y sus hilos no cancelables. Los
lotes se dividen por conversación y tamaño serializado (2 MiB). El filtro final inspecciona el protobuf
completo y elimina recursos/scopes, eventos, links, texto de errores y atributos
fuera de allowlist. Los costes no se calculan; Realtime conserva métricas nativas
sin sumar aliases de tokens y descarta latencias negativas/no disponibles.

`observability` en metadata del historial muestra sesión/traza, versión de
política, contenido omitido/redactado/parcial y códigos de degradación.
`export=unverified` significa que no se comprobó la ingestión por sesión; ni el
encolado ni una aceptación HTTP prueban presencia en UI. Las consultas y exportaciones de
`scripts.historial` muestran las referencias aun con Langfuse detenido. La purga
PostgreSQL no borra Langfuse: consulte el procedimiento separado del montaje.

Las métricas proceden de `RealtimeModelMetrics` de LiveKit: TTFT se expresa en
segundos (`gen_ai.response.time_to_first_chunk`) y el inicio de generación en UTC
(`completion_start_time`). Los subtotales de modalidad y razonamiento se conservan
como `anita.usage.*`, fuera de las categorías que Langfuse suma. La caché es
subconjunto de entrada. Las copias de diálogo son spans instantáneos. Las inferencias
Realtime y tools nativas se difieren hasta el cierre y se publican una sola vez,
con los mismos IDs, padre, tiempos y métricas; la herramienta incorpora argumentos
originales estructurados y resultado tipado redactados. Se preservan campos omitidos,
`null`, cadenas vacías y tipos, sin completar defaults en el input observado.

`Messages` recibe mensajes OpenAI con `role`/`content`, `assistant.tool_calls` y
resultados `tool` correlacionados por call ID. Cada generación sigue representando
una inferencia real: su IO es **conversación observada**, identificado con
`anita.io.source=observed_conversation` y
`anita.io.limitation=realtime_provider_context_not_captured`. No es una copia del
request/contexto del servidor Realtime: audio, instrucciones y estado exacto del
proveedor no están disponibles. El mensaje del asistente se enlaza mediante
`ChatMessage.metrics.provider_request_ids` y `gen_ai.response.id`; una tool se
enlaza solo a la única inferencia activa bajo el mismo padre OTel cuando empezó.
Los contextos previos incluyen llamadas/resultados observados, en orden temporal.

La raíz conserva además la conversación observada en Output para Preview; su
Input contiene solo la metadata fija de procedencia/alcance del snapshot, para
evitar duplicar el diálogo. Si falta un enlace
fiable, `orphan_assistant_messages`/`orphan_tools` y `native_association_missing`
marcan contenido parcial: el respaldo de la raíz no acredita una vista Messages
completa. No se inventan generaciones ni asociaciones por proximidad temporal.
Una tool sin ejecución nativa comprobada queda como copia SPAN, sin contar otra
invocación. El límite adicional de 128 snapshots nativos se diagnostica si desborda.

Reingestión comprobada en Langfuse 4.90.0: al enviar deliberadamente dos veces un
mismo lote ficticio de dos spans, la API v2 mostró primero cuatro filas con los
mismos dos IDs. Una consulta posterior, 70 segundos después del inicio del fixture,
mostró dos filas, una por ID. Se observó deduplicación eventual en este montaje;
los IDs deterministas sirven para correlacionar y no garantizan deduplicación
inmediata ni entrega exactamente una vez. Durante esa ventana, sumar filas puede
duplicar temporalmente invocaciones o consumo. Anita mantiene un solo intento de
transporte, sin reenvío automático, backfill ni nuevo outbox. Un replay manual no
es una operación inocua para los contadores.

Grabación local privada y SeaweedFS: [operación y migración](docs/grabaciones-locales.md).
Activación explícita `console --record`; upload recuperable en proceso separado.
La rama depende del PR #4; esta implementación no lo fusiona.

Después de migrar, el arranque habitual de observabilidad utiliza ambos archivos
de entorno y el override Seaweed: `docker compose --env-file .env.langfuse.local
--env-file recordings-infra/seaweed.env -f compose.langfuse.yaml
-f compose.seaweed.yaml up -d`. El compose base solo conserva la ruta de rollback
a MinIO; no usarlo solo para operación normal tras el corte.
# Salas web locales

La extensión opcional de transporte y audio automático está documentada en
[docs/salas-web.md](docs/salas-web.md). Añade servicios locales sin cambiar el
comando de consola ni iniciar micrófono por arrancar infraestructura.
