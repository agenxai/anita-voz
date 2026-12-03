# Fuentes contrastadas · 3 de diciembre de 2026

- [LiveKit: SIP participant](https://docs.livekit.io/reference/telephony/sip-participant/),
  leído por MCP oficial docs_search/get_pages: sip.phoneNumber es origen inbound,
  sip.trunkPhoneNumber destino y HidePhoneNumber omite el atributo de origen.
- [LiveKit: dispatch rule](https://docs.livekit.io/telephony/accepting-calls/dispatch-rule/):
  regla individual con aleatoriedad separa llamadas; nombres de sala pueden incluir
  caller ID y aparecer en logs internos, sin que PII redaction lo quite.
- [Langfuse: User Tracking](https://langfuse.com/docs/observability/features/users):
  Users agrupa observaciones por userId; facilita trazas y métricas por usuario.
- [Langfuse: OTel y atributos](https://langfuse.com/integrations/native/opentelemetry):
  user.id y langfuse.user.id mapean a userId; propagar a todas las observaciones,
  no solo la raíz. No enviar datos personales en baggage a otros proveedores.
- [Código de ingesta Langfuse4.90.0](https://github.com/langfuse/langfuse/blob/v4.90.0/packages/shared/src/server/otel/OtelIngestionProcessor.ts):
  el catch-all de atributos incluye user.id y admite metadata explícita que lo
  sustituye. Contrastado por el principal con ingesta real de ambas variantes.
- SDK instalado: langfuse5.2.0 `_client/attributes.py` define user.id;
  `api/observations/client.py` documenta userId bajo fields basic.
- Código base: SIP autentica antes de usar datos, filtro final actualmente elimina
  usuario y media consulta raíz con fields core,basic; el retorno se descarta hoy.
- VPS, inspección propia de solo lectura: una regla individual de nuestro trunk,
  hide_phone_number=true, un agente y cifrado requerido. Reporte privado ignorado
  `verificaciones/sip-root-vps/users-rule-preflight.stdout`; sin datos de llamadas.

La documentación acredita capacidades, no una implementación o activación
completadas. La API/UI fijada debe verificarse con teléfonos ficticios antes de
atribuir resultados al piloto o a llamadas reales.
