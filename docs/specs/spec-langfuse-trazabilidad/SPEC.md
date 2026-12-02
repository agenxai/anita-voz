---
id: SPEC-langfuse-trazabilidad
date: 2026-11-30
status: implementado-validado-local
issue: https://github.com/agenxai/anita-voz/issues/2
branch: feat/langfuse-trazabilidad
base: aa8ceb9e8a672edc59362a73e1cbac33eb0f2149
companions:
  - diseno-tecnico.md
  - datos-y-privacidad.md
  - validacion.md
sources: []
---

# Langfuse y trazabilidad de Anita

Contrato preparado antes de implementar. El usuario eligió Langfuse local con
Docker para desarrollo y consultar conversación/tools con datos personales
ocultos. Posteriormente autorizó implementarlo mediante subagente y revisión
independiente con feedback hasta cumplirlo.

## Why

El historial ya permite revisar diálogo y acciones después de colgar. Ahora el
operador necesita relacionar esos registros con la ejecución del agente: dónde
se consumió tiempo, qué inferencias y herramientas intervinieron, qué falló y qué
registros CRM participaron. Langfuse añade esa vista técnica y una proyección
redactada del contenido, conservando PostgreSQL como historial durable de Anita.

## Capabilities

- **CAP-1**
  - **intent:** El operador encuentra los registros de una conversación en el historial, las trazas, los mensajes, las herramientas y las referencias CRM.
  - **success:** Dos conversaciones tienen sesiones Langfuse distintas; cada una permite volver a su UUID y relacionar item/call IDs y referencias Twenty observadas, sin cruces ni escrituras nuevas en el CRM para correlacionar.
- **CAP-2**
  - **intent:** El operador reconstruye la ejecución del agente y reconoce fallos, interrupciones y resultados inciertos.
  - **success:** La vista incluye sesión, inferencias Realtime y tools con estados y tiempos disponibles; un error, cancelación o resultado de negocio incierto mantiene su significado al compararlo con PostgreSQL.
- **CAP-3**
  - **intent:** El operador consulta conversación y acciones útiles para depurar, con los datos personales ocultos antes de enviarlos a Langfuse.
  - **success:** La pestaña Messages muestra los turnos de usuario y Anita, las llamadas a tools con sus argumentos y resultados asociados por call ID. Preview permite inspeccionar Input y Output de las inferencias y herramientas reales. La ocultación sustituye entidades personales concretas y conserva saludo, necesidad, cantidades y datos técnicos útiles; no convierte mensajes normales completos en contenido omitido. Null, vacíos y tipos se preservan. Los datos señuelo personales y secretos no aparecen en el payload completo exportado. Ante un fallo real del filtro se omite el campo sin enviar el original. No se añaden inferencias ni tools ficticias para poblar la UI.
- **CAP-4**
  - **intent:** El operador interpreta tiempos y consumo con el significado correcto para este modelo Realtime.
  - **success:** Las métricas muestran fuente, unidades y disponibilidad; no duplican tokens ni presentan métricas de STT/TTS, costos o latencias telefónicas no observados.
- **CAP-5**
  - **intent:** El agente y el historial continúan funcionando cuando Langfuse está desactivado, caído o saturado.
  - **success:** Fallos inyectados de configuración, redacción, red y cola no bloquean el audio ni revierten el historial; las omisiones y el estado de exportación son visibles, sin reejecutar herramientas.
- **CAP-6**
  - **intent:** El operador dispone de Langfuse local para desarrollar y revisar trazas con datos aislados del CRM y del historial.
  - **success:** Un montaje Docker versionado ofrece UI autenticada, conserva una traza sintética después de reiniciar y mantiene sus almacenes y credenciales separados, sin exponerlos públicamente.

## Constraints

- Usar el UUID existente como `langfuse.session.id`; mantener separados `conversation_id`, trace ID, span ID, item ID, call ID e IDs CRM. Correlacionar solo datos observados.
- Aprovechar OpenTelemetry nativo de LiveKit; mantener un único pipeline Langfuse y aislamiento por conversación/proceso reutilizado, según el diseño técnico.
- Conservar modelo/voz, ASR, prompt, ocho schemas de tools, reglas CRM, captura y recuperación del historial. La observación no añade operaciones de negocio.
- Aplicar la política de datos del anexo antes de exportar; limitar payloads, colas y cierre. El saneamiento de secretos del historial no sustituye la ocultación de datos personales.
- Langfuse es telemetría de entrega limitada; el historial conserva su contrato durable. Una confirmación de exportación no demuestra disponibilidad en UI ni cobertura acústica completa.
- La implementación local está autorizada: dependencias, credenciales exclusivas, Docker y pruebas ficticias Realtime con CRM simulado. No iniciar micrófono, importar conversaciones humanas previas ni escribir en Twenty real para verificar Langfuse.

## Non-goals

- Hosting productivo, HA, telefonía, grabación de audio o memoria entre llamadas.
- Logs crudos completos, APM de infraestructura o trazas internas de Twenty/OpenAI.
- Migrar el historial a Langfuse, importar conversaciones previas o entrega exactamente una vez de todas las trazas.
- Gestión de prompts, evaluadores, datasets, cambios comerciales o resolver dentro de esta issue el fallo de cierre de consola seguido en #1.
- Garantía de anonimización perfecta: la proyección sigue siendo seudonimizada y requiere acceso controlado.

## Success signal

El operador abre Messages de una conversación sintética nueva y lee el diálogo
redactado de ambos lados, expande los argumentos y el resultado de las herramientas
y consulta Input/Output de la inferencia real en Preview. Localiza una tool
fallida y otra que completa el contacto, y encuentra los mismos IDs en PostgreSQL. Al repetir con Langfuse caído, el agente y el
historial siguen funcionando y queda visible la pérdida de telemetría.

## Assumptions

- La primera entrega sirve a desarrollo local. Emite métricas y spans durante la sesión y el texto redactado después de reconciliar el cierre, cuando se conocen las entidades del diálogo.
- La redacción local y las versiones compatibles quedaron fijadas y verificadas con fixtures; sus límites y evidencias están en los anexos.
- Credenciales exclusivas, proyecto Langfuse y Docker están preparados localmente. La política de retención productiva sigue pendiente.

## Open Questions

- ¿Qué plazo de conservación, personas con acceso y aviso al interlocutor se adoptarán antes de usarlo productivamente? El montaje local no resuelve esas decisiones.
- La operación en servidor y el procedimiento unificado de eliminación entre destinos requieren alcance posterior; esta entrega debe explicar el borrado separado.

## Corrección de aceptación · 30 de noviembre

La revisión con el usuario detectó una brecha real: transporte y spans correctos
no acreditaban conversación consultable. La versión inicial ocultaba mensajes
completos y no alimentaba el formato que Messages consume. El usuario confirmó
que deben verse también los inputs y autorizó corregirlo mediante subagente,
con revisión y comprobación visual independientes. La aceptación anterior queda
supeditada a esta corrección. Las trazas antiguas no se reexportan automáticamente.

El input Realtime mostrado será el **contexto conversacional observado** disponible
en los eventos públicos, con esa procedencia explícita. No se presentará como el
payload exacto enviado a OpenAI ni como el contexto interno del servidor Realtime,
que no está capturado por esta integración. Se conservan IDs, tiempos y consumo
de cada inferencia nativa sin duplicarla.

Corrección aceptada tras revisión independiente: 139 pruebas completas, audio
Realtime ficticio y comprobación visual de Messages/IO. La evidencia y los límites
quedan en `validacion.md`.
