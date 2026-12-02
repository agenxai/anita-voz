# Diseño técnico propuesto

Estado: implementada y validada técnicamente, incluido corte real y reinicio;
aceptación humana posterior pendiente. El diseño original que sigue
se conserva como contrato; estas decisiones SP-1 lo concretan:

## Decisiones SP-1 implementadas

- Consola --record interceptado por Anita: adaptador público acotado, sin RecorderIO
  nativo ni reporte JSON adicional. WAV PCM 16 estéreo a 16 kHz, canal 0 usuario / canal 1 Anita.
- Procesos terminables para escritor, validación/hash, PUT y persistencia; no threads
  abandonados. Reintentos específicos, identidad contrastada con historial y root
  consultada por API v2 antes de publicar. Constructor OTLP tipado separado.
- SeaweedFS 4.56/digest fijado y Langfuse 4.90/SDK 5.2 conservados; endpoint interno
  distinto al browser y TTL descarga 900 s comprobados. PUT 1 h es fijo en servidor.
- API pública sin DELETE: mantenimiento quiescente con backup/preflight/identidad
  elimina únicamente asociación observation_media propia output mediante SQL
  parametrizado. Otras consultas RO; no elimina otras asociaciones/media/trazas
  ni datasets. shared_retained o PATCH410/S3delete; metadata huérfana documentada.
- Detalle operativo, límites y corte/rollback: [manual](../../grabaciones-locales.md).

## Recorrido

1. El operador inicia una prueba local con grabación explícita. Antes del saludo,
   Anita ya tiene `conversation_id`, trace ID y un manifiesto privado de captura.
2. El grabador de consola captura entrada/salida en disco. El historial conserva
   diálogo/tools por su ruta actual; no se envían frames al escritor PostgreSQL.
3. Al colgar, se cierra el grabador y se verifica el contenedor de audio. Se fija
   hash, tamaño, duración decodificada, canales y cobertura conocida; se actualiza
   el manifiesto de forma atómica. Un archivo presente no prueba captura completa.
4. Un procesador separado toma los archivos listos y pide a la API de medios de
   Langfuse una URL de subida. Transfiere a su bucket privado en SeaweedFS y
   confirma la transferencia con las APIs públicas compatibles.
5. Publica una observación SPAN `anita.recording` en la traza original, con token
   de medios en Output, `session.id=conversation_id` y metadata técnica acotada.
   Langfuse resuelve el token y presenta el reproductor. Los tiempos de captura
   y de subida son campos diferentes; no se prolonga una inferencia para subir.
6. Una consulta por CLI informa estado y enlace a la traza. Si hubo fallo, el
   procesador puede recuperarlo tras reiniciar. Reprocesar no reproduce la llamada.

## Qué aporta LiveKit y qué aporta Anita

El SDK instalado 1.8.13 tiene `console --record`, genera `audio.ogg` con Opus y
canales separados, y entrega `audio_recording_path` y
`audio_recording_started_at` en `SessionReport`. En su código, canal 0 es entrada
y canal 1 salida. El reporte y `JobContext.session_directory` permiten descubrir
el archivo sin leer `session._recorder_io`. Mantener
`session.start(record=False)`: no activar la exportación de observabilidad a
LiveKit Cloud. El flag de consola es independiente en esta versión.

No es nativo el enlace de ese archivo con el UUID de Anita, la subida al bucket
de Langfuse, las políticas locales, la migración ni su recuperación. Se añaden
en módulos separados, sin concentrarlos en `assistant.py`.

La salida del grabador sigue las señales de reproducción del dispositivo y sus
interrupciones. La entrada corresponde al punto de captura de la sesión; puede
excluir intervalos con el micrófono deshabilitado y contener eco del entorno.
Ni esto ni una transcripción prueban recepción acústica perfecta. Los offsets
son de sesión y aproximados, sin alineación automática por palabra.

## SP-1 · Ensayo de compatibilidad obligatorio

Después de aprobar la spec y antes de integrar el flujo completo, usar un
entorno desechable con audio ficticio para resolver estas comprobaciones:

| Comprobación | Decisión y evidencia que debe dejar |
| --- | --- |
| Consola instalada y `--record` | Saludo y ambos canales; reporte disponible cuando se ejecuta `on_session_end`; interrupción recorta salida; permisos privados desde la creación, también del JSON de reporte que escribe el SDK. |
| Recursos del grabador | El grabador nativo usa una cola sin límite explícito en esta versión. No afirmar que está acotado. Ensayar encoder lento/fallido y memoria/cierre. Si no satisface el contrato, elegir un adaptador con colas acotadas sobre interfaces públicas de audio, con pruebas de reproducción/interrupción; no modificar privados del SDK. Registrar la decisión antes del desarrollo restante. |
| Langfuse 4.90.0 / SDK 5.2.0 | API pública de medios: solicitar URL, PUT firmado, confirmación, consulta y token reconocido por UI; comprobar deduplicación observada y hash/longitud/MIME. No asumir que `LangfuseMedia` pasa por el exportador propio. |
| Purga de medios | Comprobar cómo retirar la referencia y el objeto sin borrar otras trazas ni un medio compartido. Si requiere acceso S3 directo, aislar esa credencial en el comando de mantenimiento, sin entregarla al agente. |
| Observación después de cerrar la conversación | SPAN con mismo trace ID y parent ID válido, sin crear otra raíz ni GENERATION/TOOL. Probar UI y API, no solo HTTP 200 de ingestión. |
| Red Docker/Mac/navegador | Endpoint de medios alcanzable desde los tres puntos. Contrastar soporte real de `LANGFUSE_S3_MEDIA_UPLOAD_INTERNAL_ENDPOINT` en 4.90.0 y la resolución de hostname; no sustituir hosts de una URL ya firmada. |
| SeaweedFS | Seleccionar release estable de la edición Apache 2.0, fijar digest con soporte ARM64/AMD64 y comprobar autorización, firmas, CORS, Range, persistencia y healthchecks. No usar `latest`. |

Si hace falta cambiar servidor/SDK por incompatibilidad material, registrar el
hallazgo y proponer el ajuste antes de migrar el entorno del usuario. Un spike
fallido no autoriza degradar el resultado a un enlace que no reproduce audio.

## Separación modular

Estructura orientativa, ajustable tras SP-1 sin cambiar el contrato:

- `anita/recordings/`: modelo/manifiesto, captura y reconciliación del reporte,
  validación del archivo, estados, límites y tareas recuperables.
- `anita/integrations/langfuse_media.py`: API pública de medios, PUT en streaming
  y publicación técnica limitada. Sin credenciales OpenAI/Twenty.
- `scripts/grabaciones.py`: listar/ver/procesar/reintentar/purgar. Los nombres de
  comandos se fijan al implementar y quedan documentados; no son comandos ya disponibles.
- Compose/bootstrap de SeaweedFS, migración S3 y manual de operación en archivos
  de infraestructura separados del ciclo conversacional.

`assistant.py` solo coordina apertura/cierre y pasa dependencias. No se extiende
el servicio CRM ni se agregan tools para grabar. Migraciones SQL aditivas, si se
necesitan referencias consultables desde historial; nunca bytes en SQL.

## Identidad y manifiesto durable

Un `recording_id` UUID por conversación grabada, asociado a `conversation_id`,
trace ID y parent span ID observados. Un ID de observación estable de 16 hex
para `anita.recording` se persiste antes de publicar. No usar nombres, teléfono,
empresa o título comercial en rutas ni claves de objetos.

Antes de publicar, resolver `conversation_id` contra el registro del historial
y contrastar trace ID, padre y recording ID asignados al abrir. Si no puede
verificarse esa relación, conservar pendiente; no aceptar un destino arbitrario
solo porque figure en un manifiesto editable. La captura explícita requiere
historial habilitado e identidad disponible antes de abrir audio.

Manifestar versión de esquema, fuente `console`, hora inicial UTC, ruta relativa
confinada al directorio privado, formato/canales, tamaño/hash, duración, estado
de captura, causa de parcialidad, estado de entrega, intentos, próximo intento,
media ID y verificación. Actualizaciones atómicas y fsync; un lock exclusivo y
lease recuperable evitan dos procesadores simultáneos. Un fallo SQL no debe
borrar el archivo ni impedir descubrir su manifiesto local después.

Estados independientes:

| Dimensión | Estados mínimos y significado |
| --- | --- |
| Captura | `disabled`, `recording`, `finalized`, `partial`, `missing`, `failed`, `unknown`. `finalized` significa cierre y archivo decodificable, no certificación de cobertura acústica total. |
| Entrega | `not_requested`, `pending`, `uploading`, `uploaded`, `published`, `verified`, `failed`, `missing_trace`, `cancelled`. Un 2xx no equivale a `verified`. |
| Borrado | tombstone local previo al borrado remoto; distingue pendiente, verificado y fallo. Bloquea reintentos aunque existan copias viejas del manifiesto. |

Al reiniciar, `recording` sin proceso propietario se reconcilia como cierre
abrupto; no se declara `finalized` por existir el archivo. Un Ogg parcialmente
decodificable puede conservarse como `partial`, pero no subirse como completo.
`uploading` con lease vencido vuelve a una tarea recuperable. El hash y media ID
permiten continuar desde el paso que falta, sin duplicar grabaciones lógicas.
La deduplicación Langfuse es eventual: verificar por IDs; no prometer exactamente
una vez ni usar solo ETag como prueba de integridad.

## Captura, cierre y entrega sin bloquear conversación

No hacer HTTP/S3 ni hash de todo el archivo en callbacks de audio. Escribir y
codificar fuera del bucle de voz; colas, memoria, disco y tiempos tienen límites
explícitos. Errores/overflow señalan pérdida; nunca frames descartados en silencio.

Propuesta local: una sesión grabada a la vez, duración máxima 30 minutos,
archivo máximo 100 MiB, spool máximo 1 GiB y margen libre mínimo 512 MiB.
Validar espacio y permisos antes de capturar; no borrar pendientes para admitir
otra sesión. El límite de duración/tamaño termina de forma controlada la prueba
grabada y deja causa visible, en vez de seguir anunciando grabación completa.
Fallo del encoder: detener captura, marcar fallo y permitir continuar la charla.
Un vigilante no autoriza crecimiento de cola sin límite entre comprobaciones.

El cierre existente conserva su deadline de observabilidad de 5 s; no se añade
transferencia de audio a él. Captura/finalización/manifiesto tienen un presupuesto
local adicional máximo de 5 s, dentro del timeout global actual de 30 s. Si no
se finaliza a tiempo, conservar parcial/unknown y terminar sin hilos/tareas
abandonados. Probar el cierre real de consola de la issue #1.

El procesador de archivos es otro proceso explícito, con un comando para un
barrido y opción supervisada local; no un hilo daemon del agente. Concurrencia 1,
lectura por bloques, conexiones/lecturas con timeout y deadline total 120 s por
intento. Hasta 5 intentos por tarea con backoff; agotarlos deja fallo consultable
y requiere reintento manual. No hay bucle infinito ni reproducción de tools.

## Medio y observación en Langfuse

Preferir API pública de medios con contenido `audio/ogg`, tamaño y hash del
archivo final: solicitar URL/media ID, PUT firmado y registrar estado de subida.
Guardar solo IDs; nunca persistir la URL firmada. Tras subir, publicar el token
de medios documentado en Output de `anita.recording`. Un objeto privado copiado
por S3 sin este registro no basta para que Langfuse lo muestre.

Publicar mediante una ruta OTLP propia y estrecha, construida con campos tipados
y sin contenido arbitrario del reporte. No reabrir el contexto global de una
conversación ya cerrada ni desactivar el filtro general. El exportador actual
olvida conversaciones al cerrar: SP-1 debe validar esta ruta posterior con
identidad explícita y aislamiento, sin permitir la salida tardía de spans nativos.
El SPAN de entrega mide la entrega; captura inicia/termina en metadata aparte.

Reutilizar los mismos trace/observation IDs al reintentar. No actualizar el
snapshot de chat raíz ni duplicar sus mensajes. No agregar tokens, costos ni
atributos de generación. Verificar que Messages conserve sus tools e inputs.

Si la traza original aún no es consultable, esperar y reintentar de manera
acotada. Si nunca existió o fue eliminada, dejar `missing_trace` y el archivo
local: no recrear automáticamente una traza borrada ni inventar inferencias
perdidas. La recuperación de audio no modifica el contrato best effort previo.

## SeaweedFS y migración

SeaweedFS tendrá volumen propio persistente y configuración S3 con autenticación
obligatoria. Eventos usan endpoint interno; medios usan endpoint firmado
alcanzable por Mac/navegador y, cuando haga falta, un endpoint interno compatible.
`FORCE_PATH_STYLE=true`; conservar bucket `langfuse`, prefijos y claves de objetos
actuales para que las referencias guardadas sigan funcionando. Credenciales
locales separadas, privadas e ignoradas. Solo el puerto S3 necesario se publica
en `127.0.0.1`; master/filer/admin quedan internos. CORS para el origen exacto de
Langfuse, incluyendo GET/HEAD/PUT y cabeceras realmente usadas por firma/Range.

Migración después del ensayo aislado:

1. Inventariar sin contenido personal los buckets, objetos paginados, tamaños y
   hashes de contenido; tomar baseline de trazas/observaciones y respaldar la
   configuración privada y datos necesarios. Validar espacio y capacidad de restaurar.
2. Parar emisores y poner web/worker en mantenimiento; comprobar colas drenadas
   o registrar y preservar su estado. No copiar mientras haya escrituras activas.
3. Mantener MinIO y su volumen intactos, accesibles solo para la migración.
   Copiar objetos por API S3, preservando claves, bytes y metadata necesaria.
   No asumir que copiar el directorio físico entre productos funciona.
4. Comparar inventario completo origen/destino y hashes; no basta contar objetos
   o comparar ETags. Ante diferencia, abortar el cambio de endpoints.
5. Cambiar configuración, arrancar web/worker, comprobar baseline anterior y un
   medio/traza sintéticos nuevos, luego reiniciar y volver a comprobar persistencia.
6. Conservar origen y respaldo para rollback, sin borrado automático. Si se
   necesita volver después de nuevas escrituras, parar escritores y copiar al
   origen los objetos nuevos/cambiados antes de reactivar la configuración vieja.

Nunca usar `down -v`, reemplazar bases del historial/Twenty, regenerar usuarios
Langfuse o mezclar datos de pruebas con el entorno del usuario. Documentar
rollback y dejar evidencia del ensayo antes del corte real.


## Corrección de Ctrl+C al grupo y recuperación explícita

La primera aceptación humana detectó un caso distinto de SIGKILL dirigido: la
terminal envía SIGINT al grupo foreground entero, incluido el encoder. El padre
cerraba historial y proceso correctamente, pero el hijo dejaba PCM con longitudes
WAV iniciales y `encoder_failed`. No se presenta esa captura como finalizada.

`recordings/signals.py` bloquea SIGINT durante `Process.start` y restaura la máscara
del padre incluso si spawn falla. Cada target hijo instala SIG_IGN y después
lo desbloquea: también queda protegido el bootstrap previo a importar el target.
El padre conserva Ctrl+C y ordena cierre por IPC; deadline, kill y reap siguen
activos. Se aplica a encoder y workers de archivo/PUT, sin cambios al SDK.

`recuperar-pcm` requiere cierre e identidad PostgreSQL, encoder ausente, locks y
ninguna entrega/tombstone. Lee solo metadata/lifecycle, nunca turnos o tools.
Una operación terminable valida el header PCM fijo propio y copia el original
privado antes de reparar una copia y reemplazar atómicamente el WAV. Reintentos
comparan hash del actual contra original y reparación determinista. El resultado
conserva `encoder_failed`, fija `capture=partial` y deja entrega pendiente. No
infiere continuidad ni inventa muestras faltantes. Backup/temporales se incluyen
en capacidad y en ambas vías de purga local; respaldos operativos externos tienen
retención independiente. Procedimiento y límites en el manual de grabaciones.
