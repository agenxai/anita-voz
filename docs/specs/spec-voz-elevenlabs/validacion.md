# Validación y aceptación

Estado: implementación y validación técnica completadas el 3 de diciembre;
V12 queda pendiente de escucha humana. Las simulaciones de errores se distinguen
de las llamadas a proveedores reales en el resultado siguiente.
Sol implementa y entrega evidencias; el principal repite las comprobaciones
relevantes y devuelve feedback hasta resolver los hallazgos de la entrega.

| ID | Comprobación | Evidencia exigida |
|---|---|---|
| V1 | Default OpenAI sin clave Eleven y sin activación por clave presente | sesión con contrato anterior, voz/modelo/transcripción/tools iguales |
| V2 | Proveedor inválido, clave/voz ausentes, ID mal formado | fallo previo a audio, error acotado y sin secretos |
| V3 | Cuenta, modelo y ambas voces | acceso verificado y muestras breves con configuración anotada; principal/alternativa explícitas |
| V4 | Audio real de entrada → Realtime texto → plugin Eleven real | salida PCM no vacía y transcripciones coherentes, sin micrófono ni bocinas |
| V5 | Function calling con CRM simulado | alta y actualización tardía, mismos IDs, sin escrituras Twenty ni repetición por TTS |
| V6 | Interrupción antes del primer frame, durante voz y cierre pendiente | tareas terminan; historial señala interrupción y no presenta cola no reproducida como escuchada |
| V7 | Langfuse API y UI | ambos lados, input/output de inferencias, args/resultados de tools, metadata voz efectiva, spans TTS técnicos, correlación exacta y tokens no duplicados |
| V8 | Grabación y publicación por finalización normal | ambos canales, hash/PCM, misma CID/traza/padre, entrega verified por publicador automático; sin invocar subida/reparación manual |
| V9 |401/403, voz no accesible,429, timeout/desconexión y fallo redactor/Langfuse | límites finitos, diagnóstico saneado, no tools duplicadas; primer TTS no recuperable cierra job sin esperar umbral de3; siguiente sesión funciona |
| V10 | Secretos | clave ausente de repr, logs, journal, trazas OTLP, reportes versionados y bundles; archivos privados0600 |
| V11 | Reapply y reversión | snapshot dentro del lock; config selectiva persiste, cambio/rollback en idle con gate propio; agente estable/registrado antes de abrir admisión; ninguna llamada cortada ni servicios ajenos reiniciados |
| V12 | Escucha humana posterior | usuario compara acento/naturalidad y conversación telefónica; guardar resultado separado de aprobación técnica |

V9 incluye fallo durante saludo y respuesta posterior, no espera otro turno;
conexión5s/reintento1, inactividad de audio15s después del primer texto y cero
reintentos tras audio parcial. V8 admite `delivery=verified` si la grabación
del audio efectivamente reproducido está íntegra aunque la síntesis haya fallado.

## Automatización

Pruebas nuevas de configuración/factoría/errores junto a las regresiones de
ensamblaje, historial, proyección/seguridad, grabación y SIP. PostgreSQL de tests
exclusivo, sin reutilizar DB de desarrollo ni del VPS. Ejecutar suite completa
sin omitir pruebas requeridas, lock frozen/check, compileall y diff-check.

Una fixture que contiene solo texto no demuestra TTS ni comprensión de audio.
El E2E usa audio sintético de entrada y servicios reales para la ruta nueva;
CRM simulado. Cubrir por lo menos dos sesiones consecutivas y una interrupción.
Medir espera al primer audio y tiempos observados, sin convertirlos en SLA.

El audio/diálogo y respuestas originales de proveedores quedan en verificaciones
privadas ignoradas0600. Versionar solo resumen saneado de resultados, comandos,
límites y revisiones. Un mock no acredita acceso API, acento o funcionamiento
telefónico. La escucha humana V12 puede quedar pendiente explícitamente cuando
la entrega técnica se entregue al usuario para probar.

## Resultado independiente del principal · 3 de diciembre

- **305/305 pruebas sin skips**, 30.315 s, PostgreSQL exclusivo y Docker reales.
  `uv lock --check`, instalación frozen en entorno nuevo, imports1.8.13,
  compileall y diff-check correctos. No se actualizó el resto del stack.
- V1–V2: configuración/defaults/ensamblaje y errores previos al audio probados.
  V3: ambas voces seleccionadas estaban en la biblioteca compartida pero aún no
  en My Voices; se asociaron exactamente esas dos, con respuesta200 y lectura
  posterior. Cuenta existente, sin compra ni cambio de plan. Muestras API de
  ambas voces y plugin real correctos; la voz principal es Valentina–Paisa y la
  alternativa Sofía–Natural and Conversational. Sin escucha humana.
- V4–V5 y V7–V8: dos llamadas consecutivas por transporte LiveKit aislado, con
  OpenAI Realtime, ElevenLabs, Egress y Langfuse reales y CRM en memoria.
  Cada una dejó seis turnos, cuatro tools (crear empresa/persona/oportunidad y
  actualizar persona), seis generaciones con IO, cuatro spans TTS técnicos y
  cero asociaciones huérfanas. Historial closed/synced, audio finalized/verified
  automáticamente; ningún comando de publicación/reparación manual.
- Identidades independientes: `0c75ede7-c933-44b1-8ef7-b4cd691d9ef6` /
  `c5a2d57b531a5a55d288bae4ea85e3de` y
  `71284676-2227-4507-8499-21bcdc8a1f7a` /
  `2d44eee47ee1732fee3ef81603f25071`. CID/sesión/raíz/padre, metadata efectiva,
  tokens y argumentos/resultados comprobados por API; Messages y reproductor
  WAV de1:11 comprobados en UI. Duplicados transitorios de la API se agrupan por
  el mismo observation ID al auditar; no se afirma entrega exactamente una vez.
- Audio: descarga firmada200 y SHA256 idéntico al manifiesto; ambos canales
  activos. Correlación de las entradas conocidas superior a0.78 y fragmentos
  contiguos de la voz recibida por el cliente superiores a0.99 frente al archivo
  guardado. El inicio incluye silencio/red de reproducción: se contrastan
  secciones habladas, sin reconstruir audio desde el texto.
- V6: cancelación anterior al primer frame con AgentSession real y proveedor
  simulado, e interrupción durante ElevenLabs real después de0.690 s emitidos;
  segunda respuesta en la misma sesión de1.672 s, sin errores y streams cerrados.
  Las llamadas de sala también colgaron con continuación de voz pendiente.
- V9: errores401/403/404/429, timeout/desconexión, agotamiento del único retry y
  fallo tras audio parcial simulados; límites y ausencia de replay comprobados.
  AgentSession real cerró al primer error TTS definitivo y saneó el cuerpo.
  La revisión quick encontró timeout envuelto por plugin1.8.13 en HTTP−1; Sol
  preservó retryability y añadió seis escenarios de regresión. Fallos de
  redactor/Langfuse conservan sus pruebas anteriores en la suite completa.
- V10: archivos privados0600, clave excluida de repr, filtros/canales OTLP y
  journal probados; escaneo literal de secretos sobre los cambios sin hallazgos.
- V11: instalación de código/lock verificados contra baseline en el VPS, tras
  gate propio e idle; solo agente detenido/reiniciado. Activación, reapply,
  rollback a OpenAI y reactivación de ElevenLabs reales correctos: proceso con
  voz exacta, config0600, otros secretos conservados, worker registrado/healthy
  y sin gate al terminar. Invocaciones SIP/publicador sin cambios; no cambios
  Twilio/DNS/Server/Egress/Traefik/almacenes. Síntesis streaming silenciosa desde
  VPS:19 frames,2.873 s PCM, recursos cerrados. Estado final ElevenLabs activo.

Evidencia privada ignorada: `verificaciones/voz-elevenlabs-principal/` (regresión,
fallos/cancelación, dos llamadas/auditoría, muestras, capturas UI y operación VPS).
Las primeras fixtures fallidas se conservaron para diagnóstico: un lanzador sin
main guard reejecutaba el publicador durante spawn; otro cliente enviaba el turno
siguiente antes de terminar el anterior. Se corrigieron solo esos verificadores
y se repitió el recorrido completo; no son pruebas aprobadas del producto.

V12 sigue pendiente: el usuario debe comparar acento/naturalidad y conversar por
el teléfono existente. Las pruebas técnicas no acreditan esa preferencia ni
capacidad/concurrencia productiva. No se abrió micrófono/bocinas, no se escribieron
registros Twenty reales y no se realizaron pruebas de carga.


Diagnóstico del despliegue: el primer uv sync del principal heredó máscara077 y
el paquete nuevo quedó0700/0600. Root podía sintetizar, pero `anita-voz` importaba
un namespace vacío y fallaba con AttributeError(TTS) antes del historial. Se
confirmó mediante import como ese usuario y reproducción independiente de Sol.
Se corrigieron solo directorios0755/archivos0644 del paquete público y dist-info;
credenciales intactas0600. Se retiró una instrumentación transitoria de frames
sin mensajes/valores y se restauró `agent.py` con SHA exacto. La guía exige máscara
adecuada al instalar código y verificar import como usuario de servicio. Este
fallo operacional no requirió modificar el código del producto.


Sonda final en el VPS tras corregir permisos: CID
`8dbce214-d3a4-4574-808e-c9b9136a5c5f`, traza
`d2712c4241dc57e5d0103eb8de8726f3`, diez comprobaciones correctas: saludo recibido
11.68 s, transcripción, cero tools, historial closed/synced, voz exacta, misma
sesión/raíz, publicación automática y descarga firmada con hash correcto, sin
reiniciar el agente. Fue deliberadamente saludo con entrada silenciosa: captura
`partial/unilateral_audio`, no una conversación de ambos lados. La prueba completa
bidireccional es la de las dos salas aisladas descrita arriba; PSTN con la nueva
voz y preferencia de acento quedan para la aceptación humana V12.
