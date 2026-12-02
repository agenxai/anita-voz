# Plan de validación y revisión independiente

Estado: **implementada; corrección de cierre Ctrl+C en revisión**. SP-1, PCM real, revisión
independiente, 171 tests tras R12, corte real, conservación de objetos/trazas y
reinicio verificados por el principal. Evidencia privada en verificaciones/ y
recordings-infra/backup/. UI final verificada por reproducción completa silenciada;
La aceptación humana posterior descubrió un fallo de Ctrl+C: el grupo de procesos
incluía al encoder y lo interrumpía antes de cerrar el header. Esa aceptación no
está completada. Corrección y recuperación explícita en revisión; fixtures nuevos
sin dispositivos ni OpenAI. El implementador no consulta ni modifica audio humano.
El implementador aporta evidencia y el agente principal reproduce los criterios
esenciales con procesos/datos propios. No se acepta solo «tests verdes» ni una
respuesta 2xx. No utilizar conversaciones humanas antiguas para la verificación.

## Puertas de trabajo

1. **Aprobar la spec.** Hasta entonces solo rama, documentos y comprobaciones de
   consistencia. No subagente implementador, dependencias, despliegue ni audio.
2. **SP-1 aislado.** Resolver captura pública, cierre, límites, endpoint firmado,
   API/token, publicación posterior y reproductor OSS. Registrar versiones,
   decisión del grabador y riesgos observados. Corregir incompatibilidades antes
   de extender el código o migrar los datos locales.
3. **Implementar y revisar.** Subagente implementa; principal inspecciona diff y
   pruebas, reproduce fallos, devuelve hallazgos y repite hasta resolverlos.
4. **Ensayar migración y rollback** en volúmenes/puertos propios; después
   migración local con respaldo y verificación completa de objetos anteriores.
5. **Comprobar UI y audio sintético** en el montaje final; dejar guía concreta
   de dónde abrir el reproductor. Solo después ofrecer la llamada humana.
6. **Aceptación humana posterior.** El usuario pide el arranque; se informa
   grabación, se listan dispositivos, se habla y se cuelga cuando lo solicite.
   Verificar escucha desde Langfuse, IDs y cierre del micrófono. Nunca dar esta
   prueba por realizada con una muestra sintética.

## Matriz mínima de aceptación

| ID / capacidades | Prueba independiente y resultado esperado |
| --- | --- |
| V-01 / CAP-1 | Audio ficticio determinista diferente por canal, con saludo, silencios y duración conocida. Decodificar archivo: canales correctos, señales esperadas, orden y offsets con error máximo de 250 ms en el fixture controlado. Comparar duración de audio, no solo duración del reporte; no extrapolar esa tolerancia a recepción acústica humana. |
| V-02 / CAP-1 | Interrumpir a Anita a mitad de reproducción. No presentar la cola generada pero nunca reproducida como escuchada. Contrastar el punto de corte y el evento de interrupción; reconocer incertidumbre del dispositivo. |
| V-03 / CAP-1,3 | Ctrl+C/SIGINT al grupo completo durante captura y durante bootstrap; padre cierra, hijos sobreviven hasta IPC, PCM exacto y procesos recogidos. SIGKILL durante captura, contenedor truncado, encoder fallido y falta de reporte. Nuevo proceso descubre archivo/manifiesto, preserva lo recuperable y marca parcial/fallido/unknown; nunca completo por defecto. |
| V-04 / CAP-1,3,5 | Encoder lento, cola saturada, disco sin espacio, spool lleno, duración/tamaño máximos y timeout de cierre. Medir memoria/lag/cierre y verificar límites; pérdida siempre visible, sin crecimiento indefinido ni bloquear tools/historial. Una cola nativa no acotada no pasa por omitir el escenario. |
| V-05 / CAP-2,6 | Realtime real con audio ficticio y CRM en memoria: incluir alta y actualización sobre el mismo contacto, relacionar call IDs con historial. API/UI muestran misma sesión/traza, Messages con ambos lados/tools/inputs y un SPAN de grabación reproducible. No duplicar generaciones, tools ni tokens. |
| V-06 / CAP-2 | Dos conversaciones concurrentes o sucesivas en proceso reutilizado: archivos, tokens, trace IDs y parent IDs no se cruzan. Archivo no puede publicarse en otra sesión modificando solo un campo inconsistente del manifiesto. |
| V-07 / CAP-2,3 | Interrumpir tras pedir media ID, durante PUT, después de PUT y después de publicar antes de ack local. Reiniciar y reintentar; mismos IDs y un solo recurso lógico tras dedupe eventual. Verificar contenido descargado por hash. |
| V-08 / CAP-3 | Langfuse caído, SeaweedFS caído, timeout, credenciales incorrectas y URL vencida. Charla/historial no dependen del upload; archivo pendiente durable, diagnóstico sin secretos y límites de reintentos cumplidos. Recuperar desde otro proceso con traza original disponible. |
| V-09 / CAP-3,5 | Traza ausente o borrada, tombstone previo y procesador con lease vencido. No recrear raíz ni revivir una grabación purgada; estado missing_trace/cancelled visible. Dos procesadores no toman la misma tarea a la vez. |
| V-10 / CAP-4 | Fixture S3 con paginación, objetos binarios, metadata y prefijos existentes. Migrar; inventario y hashes completos idénticos. Diferencia deliberada aborta corte. Reinicio conserva objetos y consulta de trazas previas. |
| V-11 / CAP-4 | Rollback ensayado antes y después de nuevos objetos en destino; conservación de escrituras nuevas y bases. No comandos destructivos de volúmenes ni regeneración de credenciales existentes. |
| V-12 / CAP-5 | GET/listado sin firma denegados; firma inválida/vencida denegadas. UI autenticada obtiene reproducción y Range con CORS correcto desde navegador del Mac. Sin exposición en interfaces externas ni puertos administrativos. |
| V-13 / CAP-5 | Señuelos PII/secretos en diálogo, errores, rutas y reporte. Audio original solo en destinos autorizados; texto sigue redactado. Capturar payload completo OTLP/HTTP/logs/manifiesto para confirmar ausencia de bytes, base64, URLs firmadas y secretos fuera de PUT autorizado. |
| V-14 / CAP-5 | Purga completa e interrumpida, trabajo simultáneo y medio deduplicado compartido. Tombstone impide resurrección y se comprueba ausencia del objeto cuando corresponde. Datos de otras conversaciones permanecen. |
| V-15 / CAP-6 | Llamada humana posterior: reproducción de usuario y Anita desde UI, correlación contra PostgreSQL fresco, archivo privado, storage verificado y ningún proceso/dispositivo de audio vivo al colgar. Requiere petición del usuario. |

## Regresión y evidencia

Ejecutar la suite existente con PostgreSQL aislado y las pruebas nuevas del
flujo; comprobar que no haya skips ocultando integraciones requeridas. Verificar
lock/dependencias, configuración Compose sin imprimir secretos, compilación,
diff y escaneo de credenciales. No modificar prompt, ocho schemas o reglas CRM
para hacer pasar las pruebas de audio. No escribir en Twenty real.

Evidencias privadas ignoradas en `verificaciones/`: IDs ficticios, inventario/hash,
tiempos y límites medidos, códigos de estado, capturas de UI y archivos de audio
ficticio. Evidencia saneada versionada en documentación, sin transcripción ni
grabaciones humanas. Distinguir comprobación automática, escucha sintética y
prueba humana. Un screenshot del reproductor no acredita que haya sonido:
decodificar/contrastar archivo y confirmar reproducción efectiva en navegador.

Cerrar la entrega técnica solo al cumplir CAP-1…CAP-6 y resolver hallazgos del
principal. Si queda pendiente la llamada humana, decirlo expresamente; no marcar
esa aceptación como realizada. PR hacia `develop` manteniendo la dependencia
del PR #4 visible hasta que se integre.

## Ejecución implementada

Ver [manual de comandos](../../grabaciones-locales.md). La implementación y la
revisión independiente validaron PCM real, recuperación, ciclo de vida y suite
completa. Los primeros checks de formato anteriores a R11 no acreditan señal y
se conservan únicamente como evidencia del hallazgo corregido.

### Verificación final del implementador tras R11

- Suite completa: **169 tests, sin skips, 25.953 s** con PostgreSQL aislado.
- Realtime ficticio CID `55ec74d5-91e4-4751-8345-07c548b60dde`, traza
  `bd5a5baeab2f07101a1f21c05bb17de5`: **32/32 checks**, cuatro tools/alta y
  actualización sobre la misma persona, diálogo/IO y grabación en la misma traza.
- PCM decodificado: 75.87675 s; RMS usuario/Anita 3250.68/1387.76; actividad
  24.56/18.03 s. Correlación con cada fixture y con el saludo generado: **1.000**.
  Captura finalized/cause none, entrega verified; cierre local+telemetría 2.711 s.
- Purga exclusiva nueva: `recordings-purge-exclusive.json` verifica asociación
  propia ausente después de reupload idéntico en otra raíz, URL previa 404 antes
  de reupload, tombstone y copia local ausente. Purga compartida conserva otra
  observación y un dataset (dos referencias), elimina solo la asociación propia.
- Lock/compilación/diff correctos; 96 archivos escaneados sin valores de
  credenciales locales. Objetos, audios y reportes personales siguen ignorados.

La primera evidencia Realtime previa a R11 no acredita señal: el principal detectó
RMS 0 por frame_limit. Después de fragmentación, las ventanas largas fallaron por
SyntheticInput(.02+overhead), que añadió huecos de 100 ms; ventanas cortas distribuidas
confirmaron voz exacta y deriva monótona. Se corrigió el reloj del fixture con
pacing absoluto, sin bajar umbrales ni relajar el contrato de captura. La evidencia
final anterior sustituye esos ensayos fallidos, que se conservan para auditoría.

### Verificación independiente del principal tras R11

- Realtime ficticio CID `75f8e20d-a058-4fef-88e2-bcaccc7ef82c`, traza
  `08b63da2ced83ad5e398b31efb562dbb`: **32/32 checks**. PCM decodificado
  de **79.1608 s**, correlación con cada fixture y saludo **1.000**; cierre
  **2.456 s**. R11 queda resuelto por repetición independiente, sin bajar umbrales.
- Recuperación offline y reintento: **11/11 checks**, con identidad y tiempos de
  observación inalterados. No repite OpenAI ni CRM.
- Reproductor en navegador: `readyState=4`, avance efectivo con audio silenciado.
  Acredita carga, decodificación y reproducción del navegador, sin abrir bocinas
  ni sustituir una escucha o llamada humana.
- Suite independiente: **169 tests, sin skips, 23.989 s**.

### Cierre técnico independiente tras R12

R12 cerró los pipes y el descriptor Process incluso si falla la creación o el
arranque de los workers de filesystem/PUT; un hijo parcialmente arrancado se mata
y recoge. Los errores de inicio se convierten en códigos saneados. Dos pruebas
nuevas cubren constructor fallido, spawn sin PID y spawn parcial con PID en ambas
funciones (seis escenarios). Captura, encoder y harness no cambiaron por R12.

La suite completa independiente posterior pasó **171 tests, sin skips, 26.045 s**.
Los conteos de 169 anteriores corresponden a la revisión previa a esta corrección.

### Corte real y reinicio verificados por el principal

- Respaldo privado en `recordings-infra/backup/root-20261201/`: **cinco volúmenes**
  y restauración lógica de PostgreSQL real comprobada en entorno aislado.
- Copia inicial exacta de **78 objetos**, comparando bytes por hash y metadata.
  Después de una llamada ficticia nueva y del reinicio, los 78 originales siguen
  intactos; el destino contiene ahora 87 objetos. El origen y volumen MinIO se
  conservan, sin borrar ni recrear sus datos.
- Metadata de tres trazas anteriores idéntica: **30/74/36 observaciones**. La
  comparación no leyó ni reexportó su diálogo humano.
- SeaweedFS opera como backend real. Puerto temporal MinIO cerrado; acceso S3
  anónimo 403 y CORS local correctos. Operación habitual: UI 3000 y S3 9090, solo
  loopback y con credenciales locales privadas.
- Prueba ficticia del montaje real CID `85354f61-6b3e-4dbd-b854-ccf5f168046e`,
  traza `0e3f25f69731d4417c2fede2656ebc2b`, observación
  `6e3c2b91d7564c67`: **32/32 checks**, PCM de **71.9907 s**, correlación con
  ambos fixtures y saludo **1.000**, cierre **3.055 s**.
- Tras reinicio: **10/10 verificaciones**, evidencia privada ignorada
  `verificaciones/audio-final-root.json`.

### UI final después del reinicio

El principal abrió en `http://localhost:3000` la traza
`0e3f25f69731d4417c2fede2656ebc2b`. El reproductor cargó y terminó el archivo
completo de **71.990688 s**: `readyState=4`, `ended=true`, `error=null`,
`muted=true`. Captura privada ignorada: `verificaciones/audio-final-ui-root.png`.
La pestaña queda abierta como entregable para consultar grabación, Messages e IO.

La implementación y su validación técnica, incluido corte, reinicio y UI final,
están completadas. Se verificó reproducción/decodificación del navegador con
salida silenciada; **no se afirma escucha humana**. Solo queda pendiente la llamada
humana de aceptación, que requiere petición expresa posterior. No se acreditan
telefonía/SIP, producción o cobertura acústica perfecta.


### R13 · señales del grupo y recuperación de encoder fallido

Suite final del implementador: **179 tests sin skips en 24.811 s**, con PostgreSQL
exclusivo de tests. Suite específica nueva: **8/8 en 2.723 s**. `compileall`,
`uv lock --check --offline`, ayuda CLI y `git diff --check` correctos. Un intento
previo falló por wakeup del fixture macOS; se corrigió exclusivamente a
`loop.add_signal_handler` y se repitió completa. No se cambió captura para ocultarlo.
El principal ya había pasado 3/3 señales al grupo con su fixture independiente.

La recuperación operativa humana preservó PCM y original exactos, quedó
`partial/encoder_failed`, entrega `verified`. El implementador no leyó ni tocó
esa grabación. La aceptación de escucha humana no se da por completada con esta
reparación; no se iniciaron dispositivos, OpenAI o Twenty en las pruebas nuevas.
