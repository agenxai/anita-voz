# Salas LiveKit para Anita y audio automático en Langfuse

**Estado: propuesta para aprobación.** Rama `feat/livekit-salas-web`, base
`46b0e8093625b278ec8bc2533f7deb2ef9ab8178`. Esta entrega contiene documentación;
no instala ni inicia LiveKit, Egress, una llamada o un procesador de audio.

El resultado propuesto es abrir la interfaz oficial adaptada, hablar con Anita,
ver las transcripciones y pulsar **Colgar**. Termina esa llamada, se libera el
micrófono y el servicio queda disponible para otra. La grabación se finaliza en
SeaweedFS y un procesador independiente la publica automáticamente en **la misma
conversación de Langfuse**, con Messages, inputs y tools todavía consultables.

## Documentos de aprobación

- [Contrato de requisitos y límites](epic-livekit-salas-web.md): diez requisitos,
  condiciones de cierre y alcance que se conservará.
- [Diseño técnico](diseno-tecnico.md): componentes, identidad, ciclo de llamada,
  Egress, cola durable, formatos y recuperación.
- [Validación](validacion.md): pruebas que debe repetir el principal y aceptación
  humana posterior; todavía no ejecutadas.
- [Fuentes contrastadas](fuentes.md): MCP LiveKit, plantilla fijada y evidencia
  del SDK/código actual.
- [Origen del alcance](requisitos-de-origen.md): solicitud, acuerdos y decisiones
  que explican los requisitos.

Los PR [#4 Langfuse](https://github.com/agenxai/anita-voz/pull/4) y
[#6 audio](https://github.com/agenxai/anita-voz/pull/6) siguen siendo dependencias.
No se fusionan por crear esta spec. La grabación de consola existente sigue
requiriendo comando manual y su aceptación humana posterior a SIGINT sigue
pendiente; esta nueva entrega probará otro transporte y otro cierre.

Se propone laboratorio local en el Mac, control durable en PostgreSQL del
historial mediante tablas propias y presupuestos técnicos descritos en el
contrato. Las imágenes y la red de Docker/ICE requieren un spike antes de
prometer compatibilidad. No incluye teléfono, número ni SIP.

Después de aprobar esta spec se podrá implementar con el subagente acordado,
revisión independiente del principal y feedback hasta cumplir la validación.

