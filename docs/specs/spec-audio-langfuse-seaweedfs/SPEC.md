---
id: SPEC-audio-langfuse-seaweedfs
date: 2026-12-01
status: implementada-correccion-cierre-en-validacion
branch: feat/audio-langfuse-seaweedfs
base: 935fb54296511644a07c2c81fa911b8e9c3f4fdf
depends_on: https://github.com/agenxai/anita-voz/pull/4
companions:
  - diseno-tecnico.md
  - datos-y-operacion.md
  - validacion.md
  - fuentes.md
---

# Audio de Anita desde Langfuse con SeaweedFS local

**Implementada; corrección de cierre en revisión.** El principal verificó la revisión
independiente, las 171 pruebas tras R12, el corte real a SeaweedFS, la conservación
de objetos/trazas y el reinicio. La prueba ficticia del montaje real pasó 32/32
checks y la verificación posterior al reinicio 10/10. La UI final reprodujo el archivo completo
tras el reinicio, silenciada y sin error. La aceptación humana posterior detectó
un fallo de Ctrl+C al grupo de procesos: encoder abortado con PCM sin header final.
Se corrigen señales y se añade recuperación explícita parcial; aceptación final
pendiente de la revisión de esa corrección y la recuperación por el operador. Operación: [manual](../../grabaciones-locales.md).

## Resultado implementado

Hablar con Anita mediante el micrófono y las bocinas del Mac, como hasta ahora.
Después de colgar, abrir esa conversación en Langfuse y reproducir su audio,
junto al diálogo redactado, inputs y llamadas a herramientas ya disponibles.
Los archivos se guardan en **SeaweedFS autoalojado en Docker**, usado como
almacenamiento de medios de Langfuse. No requiere cuenta AWS ni una suscripción
de almacenamiento. La inferencia sigue utilizando la API OpenAI configurada.

Una sala LiveKit conecta participantes mediante un servidor de medios: por
ejemplo, Anita y un usuario desde un navegador, o una llamada telefónica que
entra por SIP. El modo consola actual conecta directamente los dispositivos
locales con el agente, sin ese transporte. **La spec aprobada fija consola para esta primera entrega; salas, SIP y Egress
quedan para una etapa posterior.** La aclaración de qué son las salas precedió
a esa aprobación y no implica que se hayan conectado o validado.

## Why

La transcripción y las tools permiten revisar decisiones, pero no escuchar
pronunciación, pausas, interrupciones o problemas del audio. Falta relacionar la
grabación real con el mismo `conversation_id` y la misma traza. También hace
falta sustituir MinIO conservando los objetos que Langfuse ya utiliza.

## Capabilities

- **CAP-1 · Capturar ambos lados.** Al habilitar explícitamente la grabación local, una conversación nueva produce audio de usuario y Anita, incluido el saludo, con canales identificados y una línea temporal común. Interrupciones, ausencia de archivo, límites o cierre abrupto se distinguen de una grabación finalizada. Se documenta qué observa el SDK; no se afirma que sea una medición acústica de lo que oyó una persona.
- **CAP-2 · Consultar desde la traza correcta.** Desde la sesión Langfuse identificada por `conversation_id`, el operador abre una observación `anita.recording` y reproduce el audio mediante el reproductor integrado de medios. Puede seguir consultando Messages, inputs, argumentos y resultados de tools. No necesita copiar una ruta local ni abrir una consola de almacenamiento. La grabación no crea inferencias, tools ni consumo de tokens ficticios.
- **CAP-3 · Conservar y recuperar.** El archivo y un manifiesto privado persisten antes de intentar subirlo. Si SeaweedFS o Langfuse fallan, el historial y la conversación siguen funcionando; el audio queda pendiente con causa consultable. Un comando separado puede reintentar después de reiniciar, sin otra llamada OpenAI ni escritura CRM. La recuperación no inventa las trazas técnicas que se hayan perdido.
- **CAP-4 · Migrar sin perder trazas.** SeaweedFS reemplaza MinIO en el montaje local, con volumen persistente y credenciales propias. La migración copia y verifica todos los objetos existentes, conserva las bases y permite volver al origen. Las trazas anteriores siguen accesibles después del cambio y de un reinicio.
- **CAP-5 · Controlar acceso y ciclo de vida.** El bucket es privado, el acceso S3 local exige firma, la UI requiere autenticación y las URLs de medios caducan. El operador distingue texto redactado de audio original y puede consultar, cancelar reintentos y purgar una grabación sin que reaparezca por una tarea pendiente. No se suben datos personales al repositorio ni a servicios adicionales.
- **CAP-6 · Demostrar el resultado.** Una prueba sintética independiente confirma archivo reproducible, ambos canales, IDs correctos, persistencia, interrupción, recuperación y límites. El agente principal comprueba visualmente reproducción y continuidad de Messages/IO en Langfuse antes de pedir al usuario una llamada de aceptación.

## Constraints

- Aprovechar primero `console --record` y `SessionReport` públicos de LiveKit. La integración con SeaweedFS/Langfuse, identidad, estados y recuperación sí se diseña en Anita. Contrastar todo con SDK instalado, no solo documentación actual.
- Conservar OpenAI Realtime directo, voz, prompt, ASR, ocho tools y reglas CRM; no añadir una inferencia ni transcripción para registrar audio.
- Mantener el contrato durable del historial y la telemetría actual best effort. El pequeño registro recuperable de archivos es específico de audio; no convierte todas las trazas en un nuevo outbox.
- No poner bytes, base64 ni URLs firmadas en PostgreSQL, journal de diálogo, metadata general o logs. Solo referencias y estados tipados. La excepción para el token de medios debe ser estrecha y probada.
- El audio es **original y puede contener datos personales**. La redacción de texto existente no anonimiza la voz. Grabación desactivada por defecto; uso local explícito y acceso controlado según el anexo.
- Ninguna subida por red dentro del procesamiento de frames. Cierre local acotado; transferencia y publicación recuperables fuera del proceso de conversación. No prometer captura completa si el SDK no expone esa certeza.
- No borrar ni recrear volúmenes existentes para instalar SeaweedFS; no migrar hasta superar el ensayo aislado y crear respaldo verificable.
- La rama depende del PR #4, todavía abierto al preparar la spec. Parte de su último commit; no asumir que `develop` contiene Langfuse ni fusionarlo como parte de esta tarea.

## Non-goals

- Telefonía, número colombiano, troncal SIP, LiveKit Server, salas, Redis de transporte o Egress en esta entrega.
- Plataforma productiva, HA, cifrado de disco administrado, dimensionamiento o pruebas de carga.
- Audio anonimizado, diarización nueva, evaluación automática de calidad o sincronización palabra por palabra con la transcripción.
- Memoria entre llamadas, cambios comerciales, backfill de conversaciones humanas o recuperación de audio que nunca se grabó.
- Pagar Langfuse Enterprise, AWS u otro almacenamiento administrado. No usar la función Enterprise «External Media Storage» para resolver un `s3://` privado.
- Resolver toda la issue #1 de consola; sí impedir declarar exitosa una captura cuyo cierre o liberación de dispositivos falló.

## Success signal

Una conversación ficticia nueva aparece en su sesión Langfuse con una única
grabación reproducible de ambos lados; diálogo, inputs y tools siguen visibles.
Los IDs se comprueban contra el historial desde otro proceso. Al simular caída
del destino, el archivo queda recuperable y se publica al volver, sin duplicar
la ejecución ni alterar los registros CRM. Las trazas anteriores sobreviven la
migración y el reinicio. Después, el usuario prueba una llamada nueva y escucha
el resultado en Langfuse.

## Aprobación y decisiones futuras

La aprobación confirma **consola del Mac, audio original privado, SeaweedFS local
y reproductor en Langfuse**, e implementación/pruebas ficticias. No se ha iniciado
micrófono ni importado llamadas humanas en esta implementación. SP-1 eligió WAV
y adaptador público acotado porque RecorderIO nativo no cumple límites. El comando
--record se intercepta; no se activa el grabador nativo. La excepción de purga
SQL exacta, privada y con backup se documenta en diseño/manual y memlog.
Si se prefiere incluir salas/Egress ahora, hay que ajustar el alcance antes de
desarrollar. Aviso, acceso, retención y almacenamiento del despliegue productivo
siguen pendientes; los límites locales propuestos están en el anexo.
