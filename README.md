# Anita · primer agente de voz en Python

Conversación en español con **LiveKit Agents y OpenAI Realtime directo**.
El modelo recibe y genera audio y utiliza herramientas Python para buscar y
crear y actualizar empresas, personas y oportunidades en Twenty mediante function calling.
Al detectar una necesidad comercial o de atención concreta, Anita recoge los
datos que faltan y registra la solicitud por iniciativa propia.
No incorpora Langfuse, RAG ni telefonía.
No activa un modelo adicional de transcripción de entrada.

## Funcionalidad en diseño

La rama `feat/guardar-conversaciones` contiene la
[spec del historial de conversaciones](docs/specs/spec-guardar-conversaciones/SPEC.md),
con diseño técnico y casos de aceptación. Propone guardar transcripción de ambas
partes y acciones de tools en PostgreSQL, con captura incremental y recuperación.
La grabación de audio se incorpora después. Esta capacidad todavía no está
implementada; el funcionamiento actual sigue descrito a continuación.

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
conexión a internet y permiso de micrófono para la terminal. Los auriculares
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
