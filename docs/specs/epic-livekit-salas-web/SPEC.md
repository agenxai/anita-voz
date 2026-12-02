# Salas LiveKit para Anita y audio automático en Langfuse

**Estado actual: implementado en laboratorio local, en validación y revisión
independiente; aceptación humana pendiente.** Rama `feat/livekit-salas-web`.
El usuario autorizó implementar después de aprobar la propuesta el1de diciembre
de2026. Se añadieron web, Server/Redis/Egress y servicio continuo de audio; las
pruebas nuevas usan audio ficticio y CRM en memoria, sin micrófono humano ni Twenty
real. No se ha declarado aceptación humana ni producción.

La propuesta documental original partió de
`46b0e8093625b278ec8bc2533f7deb2ef9ab8178`. Los contratos y requisitos históricos
siguientes se conservan. Operación actual en el [manual de salas](../../salas-web.md)
y resultados/cobertura en la [matriz ejecutada](../../salas-web-validacion.md).

El flujo implementado permite abrir la interfaz oficial adaptada, hablar con Anita,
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
  humana posterior. Es el contrato histórico; la matriz ejecutada enlazada arriba
  distingue servicios reales, efectos simulados, evidencias y límites actuales.
- [Fuentes contrastadas](fuentes.md): MCP LiveKit, plantilla fijada y evidencia
  del SDK/código actual.
- [Origen del alcance](requisitos-de-origen.md): solicitud, acuerdos y decisiones
  que explican los requisitos.

Los PR [#4 Langfuse](https://github.com/agenxai/anita-voz/pull/4) y
[#6 audio](https://github.com/agenxai/anita-voz/pull/6) siguen siendo dependencias.
No se fusionan por crear esta spec. La grabación de consola existente sigue
requiriendo comando manual y su aceptación humana posterior a SIGINT sigue
pendiente; esta nueva entrega implementa otro transporte y otro cierre.

El alcance sigue siendo laboratorio local en el Mac, control durable en PostgreSQL del
historial mediante tablas propias y presupuestos técnicos descritos en el
contrato. El spike local comprobó imágenes fijadas y rutas Docker/ICE en este Mac;
no extiende esa compatibilidad a otros hosts ni a producción. No incluye teléfono, número ni SIP.

La autorización posterior habilitó el desarrollo con el subagente acordado y
feedback independiente del principal. La revisión formal precede a la aceptación
humana solicitada expresamente; las pruebas sintéticas no la sustituyen.

