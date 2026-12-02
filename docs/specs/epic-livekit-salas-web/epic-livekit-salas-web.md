---
type: epic
title: "Hablar con Anita en una sala y auditar automáticamente su audio en Langfuse"
refined: true
approval: pending
risk: high
branch: feat/livekit-salas-web
base: 46b0e8093625b278ec8bc2533f7deb2ef9ab8178
sources:
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/requisitos-de-origen.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/fuentes.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-langfuse-trazabilidad/SPEC.md
  - sesion2-agentes-voz/agente-python/docs/specs/spec-audio-langfuse-seaweedfs/SPEC.md
companions:
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/diseno-tecnico.md
  - sesion2-agentes-voz/agente-python/docs/specs/epic-livekit-salas-web/validacion.md
after: []
---

# Hablar con Anita en una sala y auditar automáticamente su audio en Langfuse

## Description

El operador inicia una conversación desde la interfaz oficial adaptada, habla
con Anita y cuelga sin detener el servidor. El audio termina disponible en la
misma traza que diálogo, inputs y acciones CRM. La solicitud y las extensiones
al alcance anterior constan en `requisitos-de-origen.md`.

## Outcome

El operador puede verificar una llamada web completa en Langfuse, incluido audio
reproducible de ambos lados, sin recuperación ni publicación manual en el caso
normal, y puede iniciar otra llamada con el servicio todavía disponible.

## Requirements

- **R1 · Transporte local.** Levantar LiveKit Server y Redis de transporte propio permite crear una sala distinta por llamada; reiniciar los nuevos servicios conserva sus tareas pendientes y los almacenes existentes. Se verifica con dos llamadas y un reinicio controlado. (SOL-1, SOL-5; fuentes: LK-1.)
- **R2 · Experiencia web y transcripción.** La interfaz oficial adaptada permite conectar, escuchar/hablar, silenciar y colgar, muestra transcripciones de usuario y Anita y avisa que el audio original se conservará. La prueba no contacta al agente de demostración ni a un token server Cloud. (SOL-2, SOL-4; UI-1, LK-2.)
- **R3 · Identidad y aislamiento.** Cada llamada relaciona de forma durable su identificador de control, sala, job, conversación, traza y grabación. Las lecturas y operaciones solo afectan a la llamada autorizada; dos salas no cruzan audio, mensajes, herramientas ni archivos. (SOL-4; BASE-1, BASE-2.)
- **R4 · Colgar por llamada.** Colgar repetidamente termina una sola llamada, libera el micrófono y cierra su sesión sin Ctrl+C, sin matar el servidor y sin detener otra sala. Una segunda llamada funciona con identificadores nuevos. Cierre de pestaña y desconexión tienen resolución acotada. (SOL-3; LK-3.)
- **R5 · Grabación de ambos lados.** La grabación independiente conserva saludo, usuario y Anita con canales identificados 0=usuario/1=Anita y cronología común. Se preserva el original y se distingue captura finalizada, parcial, ausente o incierta; la verificación compara señal y contenido, además del formato. (SOL-3, SOL-4; BASE-2, LK-4.)
- **R6 · Publicación automática.** Finalizar una llamada y su archivo activa un procesamiento durable que verifica formato, identidad y hashes y adjunta audio reproducible a su traza existente en Langfuse. En el caso normal no requiere un comando ni intervención del operador y no duplica inferencias, herramientas o tokens. (SOL-3, SOL-4; BASE-1, BASE-2.)
- **R7 · Recuperación.** Reinicios, arranques inciertos, webhooks repetidos/perdidos y caídas de SeaweedFS/Langfuse dejan estados y pendientes recuperables. Los reintentos conservan identidades, respetan tombstones y nunca vuelven a ejecutar acciones CRM o inferencia para publicar audio. (SOL-4; BASE-1, BASE-2, LK-5.)
- **R8 · Continuidad funcional.** Se conservan OpenAI Realtime/voz/prompt/ASR configurados, ocho tools y reglas CRM —incluidas actualizaciones—, historial/journal/CLI, redacción, Messages e Input/Output. Consola y grabaciones anteriores siguen consultables y purgables. Se demuestra con regresión y una conversación sintética con tools. (SOL-4; BASE-1, BASE-2.)
- **R9 · Acceso y ciclo de datos.** Sesión local, tokens mínimos y salas opacas limitan cada operación a su propietario. Firmas y referencias permitidas protegen los eventos; secretos/URLs no llegan al repositorio, historial ni trazas. Cancelación y purga cubren original, derivado, temporales y tareas sin afectar medios compartidos. (SOL-4, SOL-5; BASE-2, LK-5, LK-6.)
- **R10 · Estado y prueba de trazabilidad.** La UI distingue llamada terminada de audio pendiente, disponible o fallido. La consulta técnica separa conversación, captura y entrega, con IDs correlacionables y causas saneadas. El principal verifica API, PCM y UI antes de la llamada humana de aceptación. (SOL-3, SOL-4; BASE-1, BASE-2.)

## Constraints

- **C1.** Esta aprobación habilita primero documentación. Implementación, despliegue y llamada humana tienen sus pasos posteriores; crear la spec no fusiona PR #4/#6. (SOL-1, SOL-6.)
- **C2.** El laboratorio usa componentes autoalojados y la API OpenAI ya elegida. No requiere LiveKit Cloud, AWS, Langfuse Enterprise ni proveedor telefónico. (SOL-5.)
- **C3.** No añadir otra inferencia, transcripción o TTS para capturar/publicar audio ni cambiar el comportamiento comercial para hacer pasar pruebas. (SOL-4; BASE-1.)
- **C4.** Conservar datos, credenciales y volúmenes existentes; Redis de transporte no sustituye Redis de Langfuse, y control/historial no usan Twenty ni las bases internas de Langfuse. (SOL-4; BASE-1, BASE-2.)
- **C5.** Cierre de llamada, finalización del archivo y publicación tienen estados propios. Ningún shutdown hook espera toda la transferencia; un 2xx o EGRESS_COMPLETE por sí solo no prueba medio reproducible o cobertura acústica. (LK-3, LK-4; BASE-2.)
- **C6.** Webhooks/EgressInfo completos pueden contener credenciales del request original. Solo se retiene una allowlist técnica después de verificar firma y correlación. Los cuerpos crudos no se registran. (LK-5.)
- **C7.** La publicación conserva la API/token de medios OSS existente y su observación técnica, sin usar un enlace `s3://` como sustituto ni recrear trazas borradas. (BASE-2.)
- **C8.** No realizar llamadas humanas ni escribir Twenty real para preparar la spec o las pruebas automáticas. La aceptación humana requiere petición expresa posterior. (SOL-6; BASE-1, BASE-2.)

## Done when

1. Una conversación sintética nueva funciona por navegador con audio bidireccional y transcripciones; al colgar termina esa sesión y la siguiente funciona sin reiniciar los procesos principales.
2. El audio de usuario y Anita, incluido el saludo, aparece automáticamente en Langfuse, con mismos conversation/trace IDs que Messages, inferencias y tools; hash/PCM y reproducción del navegador están comprobados.
3. Doble colgar, cierre de pestaña, arranque incierto, evento perdido y reinicios se reconcilian sin llamada huérfana permanente, publicación cruzada ni ejecución comercial repetida; otra sala sigue funcionando.
4. Caída temporal del destino deja tarea durable; al recuperarlo el publicador entrega por sí solo, dentro de límites/reintentos documentados. Purga/cancelación impiden la resurrección del audio.
5. Regresión y prueba de conservación verifican las features actuales, objetos/trazas anteriores y lectura de manifiestos v1. Se entrega operación, diagnóstico, recuperación y rollback sin borrar volúmenes.
6. Después de validar el principal, el usuario realiza una llamada nueva, cuelga desde la UI y confirma la escucha de ambos lados en Langfuse. No se presenta una reproducción silenciada o una recuperación manual como esa aceptación.

## Boundaries

- Incluye la interfaz oficial, Server, Redis de transporte, Egress, control durable y publicación automática del audio de salas.
- Se conservan las features previas; el nuevo transporte no acredita arreglar el callback legado de sounddevice de la issue #1.
- Excluye SIP, números, troncales, llamadas PSTN, transferencias telefónicas, HA, dimensionamiento productivo y despliegue público.
- Excluye memoria entre llamadas, cambio de proveedor/modelo, RAG, nuevo CRM, audio anonimizado, historial web con búsqueda o reproducción sincronizada palabra por palabra.
- No reimporta llamadas humanas anteriores ni sustituye la aceptación de consola pendiente por la prueba de salas.

## References

- intent — [Origen de requisitos](requisitos-de-origen.md), SOL-1…SOL-6.
- research — [Fuentes y evidencia](fuentes.md), UI-1, LK-1…LK-6, BASE-1/2.
- architecture — [Diseño técnico](diseno-tecnico.md), AD-1…AD-8 y contratos.
- verification — [Validación](validacion.md), V-01…V-20.
- dependency — [Langfuse #4](https://github.com/agenxai/anita-voz/pull/4), [audio #6](https://github.com/agenxai/anita-voz/pull/6).

## Notes

- Decision: 2026-12-01, el usuario pidió rama y spec antes del desarrollo, manteniendo Langfuse y las features actuales. La rama está creada; la aprobación de implementación aún no se ha dado.
- Assumption: A1 — laboratorio en este Mac, un operador local autenticado, UI propuesta en localhost:3002; agente/publicador Python en host y transporte Docker. La red y los puertos se verificarán en el spike.
- Assumption: A2 — backend Next.js propietario de sala/dispatch/token y control durable en esquema propio del PostgreSQL de historial; call_id se mapea al conversation_id generado por HistoryRecorder, sin sustituirlo desde el navegador.
- Assumption: A3 — presupuestos de ingeniería iniciales: micrófono liberado ≤2 s, cierre de sesión ≤30 s, ausencia de participante 45 s, límite primero de 30 min/100 MiB WAV y entrega ≤120 s en fixture de 90 s con servicios sanos. Son propuestas por medir, no SLA acreditado.

