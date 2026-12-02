# Origen del alcance

Entrada de [la spec](epic-livekit-salas-web.md). Fuente: solicitudes explícitas
del usuario de esta conversación, 1 de diciembre de 2026; sin diálogo de llamadas.

| ID | Requisito o acuerdo confirmado |
| --- | --- |
| SOL-1 | Crear rama y spec para levantar LiveKit Server y obtener una sala antes de implementar. |
| SOL-2 | Usar la interfaz de partida oficial para hablar con Anita y transportar sus transcripciones. |
| SOL-3 | Poder colgar una llamada sin matar el servidor; que el audio llegue a Langfuse automáticamente después de terminar. |
| SOL-4 | Langfuse continúa como plataforma de trazabilidad y se conservan las features construidas. |
| SOL-5 | Entorno autoalojado y de código abierto para el laboratorio; SeaweedFS existente y OpenAI Realtime directo se mantienen. Número y SIP serán posteriores. |
| SOL-6 | Metodología: spec para aprobar antes del desarrollo; subagente implementa y principal revisa/prueba con feedback. Llamada humana posterior cuando el usuario la solicite. |

La última petición cambia el alcance futuro respecto a las exclusiones de la
spec de audio de consola: ahora sí se proponen salas, Server, Redis y Egress.
No modifica retrospectivamente lo que esa entrega implementó y validó.

## Estado de partida verificado

- Rama nueva `feat/livekit-salas-web`, desde `46b0e8093625b278ec8bc2533f7deb2ef9ab8178`.
- PR #4 abierto hacia develop; PR #6 borrador de audio sobre Langfuse. Ninguno fusionado como parte de esta tarea.
- SDK local Agents 1.8.13, rtc 1.2.1, api 1.2.3, protocol 1.1.32.
- OpenAI Realtime directo, voz/prompt configurados, ASR español integrado y ocho tools Twenty con búsqueda, creación y actualización.
- Historial durable PostgreSQL + journal, correlación y redacción Langfuse, Messages y tools con Input/Output.
- SeaweedFS y Langfuse locales existentes. Captura WAV estéreo de consola y publicación mediante CLI separado; todavía no hay uploader automático ni grabación de sala.
- La primera aceptación humana de audio requirió recuperación manual parcial. El arreglo SIGINT pasó pruebas automáticas; la escucha humana posterior sigue pendiente.
- No hay LiveKit Server/Egress/interfaz web desplegados por este trabajo de especificación.

BMAD 7.1 fue sincronizado a petición del usuario antes de redactar esta spec.
Los cambios del harness pertenecen al workspace padre; no son componentes del
agente de voz ni un despliegue del producto.

