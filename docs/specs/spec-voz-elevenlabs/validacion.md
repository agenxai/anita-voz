# Validación y aceptación

Estado: pendiente de implementación; ninguna fila representa pruebas ejecutadas.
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
