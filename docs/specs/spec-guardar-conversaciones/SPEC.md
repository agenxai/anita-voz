---
id: SPEC-guardar-conversaciones
date: 2026-11-30
status: implementado-verificado-localmente
branch: feat/guardar-conversaciones
companions:
  - diseno-tecnico.md
  - validacion.md
sources: []
---

# Guardar las conversaciones de Anita

Este documento y sus dos anexos definen el contrato implementado en esta rama.
La spec se preparó antes del código; el usuario autorizó después su desarrollo
con GPT-6.1 Sol y verificación independiente. El alcance de las pruebas y los
límites pendientes se detallan en [validacion.md](validacion.md).

## Why

El operador necesita revisar lo que ocurrió en una conversación de voz después
de colgar o reiniciar Anita. Antes de esta funcionalidad no conservaba un historial propio y la
transcripción del interlocutor estaba desactivada. Guardar el diálogo y las
acciones de las herramientas permitirá investigar respuestas, correcciones y
operaciones del CRM sin depender de haber visto la terminal durante la llamada.

## Capabilities

- **CAP-1**
  - **intent:** El operador puede identificar cada conversación y conocer cuándo comenzó, por qué terminó y desde qué canal ocurrió.
  - **success:** Dos sesiones reciben IDs distintos; cada registro conserva fechas UTC, canal, referencias disponibles y estado de cierre, aunque el interlocutor no dé nombre o contacto.
- **CAP-2**
  - **intent:** El operador puede leer el diálogo de ambas partes y reconocer respuestas interrumpidas y transcripciones tardías.
  - **success:** Saludo, turnos del interlocutor y respuestas de Anita se recuperan sin duplicados; los finales tardíos actualizan su mismo turno y se conserva la incertidumbre de orden o reproducción cuando exista.
- **CAP-3**
  - **intent:** El operador puede saber qué herramienta se invocó, con qué datos y qué resultado se observó.
  - **success:** Cada invocación tiene un identificador correlacionado con su inicio, argumentos, resultado o error/cancelación y referencias Twenty disponibles; un resultado incierto nunca aparece como éxito confirmado.
- **CAP-4**
  - **intent:** El sistema conserva los eventos confirmados durante la conversación y permite recuperarlos tras fallos sin repetir acciones comerciales.
  - **success:** Eventos confirmados como durables sobreviven al reinicio; una caída temporal de PostgreSQL permite recuperación idempotente dentro de los límites del volumen local. Recuperar el historial no invoca Twenty ni OpenAI.
- **CAP-5**
  - **intent:** El operador puede encontrar una conversación pasada y llevarse una copia legible o estructurada.
  - **success:** Puede listar sesiones, consultar por ID o la última y exportar Markdown/JSON con diálogo, herramientas y estados después de reiniciar el agente, sin necesitar LiveKit Cloud o Langfuse.
- **CAP-6**
  - **intent:** El operador puede distinguir un historial reconciliado de uno parcial, pendiente o de cobertura desconocida.
  - **success:** Corte abrupto, fallo de transcripción, cola saturada o cierre sin reporte quedan visibles; una llamada terminada no se etiqueta automáticamente como captura completa ni como oportunidad comercial exitosa.

## Constraints

- Conservar OpenAI Realtime directo, modelo y voz actuales, español colombiano, comportamiento comercial, ocho tools y comando de arranque; habilitar transcripción añade un servicio ASR de OpenAI y su consumo correspondiente.
- Funcionar en consola y posteriormente en salas LiveKit autoalojadas. No requerir servicios de LiveKit Cloud para almacenar o consultar.
- Usar PostgreSQL como historial central de Anita, separado de las tablas y credenciales de Twenty, con escritura incremental fuera de los callbacks de audio y recuperación durable según el anexo técnico.
- Separar los datos y dependencias de cada conversación; IDs de sesión, mensaje e invocación no se sustituyen por nombre, correo o teléfono.
- Excluir claves, cabeceras, entorno, audio y prompt completo de los datos persistidos. Conservar únicamente el texto y los datos de negocio necesarios para revisar la conversación y sus acciones.
- La durabilidad comienza después de confirmar la escritura local sincronizada o la transacción PostgreSQL; no prometer pérdida cero antes de esa confirmación ni ante pérdida simultánea de todos los volúmenes.
- No abrir micrófono sin nueva petición ni desplegar telefonía o infraestructura productiva. Se autoriza implementación y PostgreSQL local aislado para desarrollar y verificar.

## Non-goals

- Grabación de audio; el usuario confirmó que se incorpora después.
- Langfuse, panel web, SIP, números telefónicos o despliegue productivo.
- Memoria entre llamadas o consulta automática del historial por el modelo.
- Resúmenes generados por otro LLM, RAG o cambios en reglas y permisos del CRM.
- Garantías distribuidas sobre escrituras de Twenty, restauración de llamadas en curso o alta disponibilidad de infraestructura.

## Success signal

Después de una conversación, el operador cierra Anita, la reinicia y consulta la
última sesión: encuentra el saludo, ambas voces en texto, una corrección de
contacto y su tool, con los mismos IDs del CRM. Si corta el proceso o falla la
base, recupera lo confirmado y ve claramente qué quedó incompleto.

## Assumptions

- PostgreSQL local en Docker con volumen propio está preparado para desarrollo; la ubicación y operación en servidor siguen pendientes. No equivale a un despliegue productivo.
- La captura es obligatoria al iniciar una sesión: si no hay ningún destino durable utilizable, se rechaza el inicio. La continuidad durante una caída de PostgreSQL depende del journal local.
- La primera versión atiende a un interlocutor por sesión y ofrece consulta por CLI al operador con acceso al equipo/base; no incorpora autenticación de una aplicación web.
- «Completa» significa todos los eventos observables reconciliados, con sus límites expuestos. La transcripción automática puede equivocarse y no demuestra cada palabra efectivamente escuchada.

## Open Questions

- ¿En qué servidor se alojarán PostgreSQL y el volumen durable cuando se salga del entorno local?
- ¿Cuánto tiempo se conservarán diálogos y exportaciones, quién podrá consultarlos y qué aviso recibirá el interlocutor? Son decisiones pendientes para el uso con personas reales, no acuerdos ya aprobados.
