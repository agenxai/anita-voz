# Validación y orden de implementación

Esta es la comprobación exigida a la funcionalidad futura. En la etapa actual
solo se verifican la especificación y el cambio de documentación en Git; no se
ha ejecutado ninguna conversación para probar esta funcionalidad.

## Casos de aceptación

| Caso | Evidencia requerida | Capacidad |
|---|---|---|
| Saludo y conversación de varios turnos | Una consulta después del reinicio recupera ambas partes, IDs y tiempos disponibles. | CAP-1, 2, 5 |
| Final de usuario llega después de Anita | Mismo item actualizado, sin duplicación; orden de habla o incertidumbre visible, distinto del de recepción. | CAP-2 |
| Parciales y finales repetidos | Una proyección de turno, revisiones preservadas; no unir dos frases iguales de turnos distintos. | CAP-2, 4 |
| El usuario interrumpe a Anita | Se marca interrupción; texto no reproducido no se presenta como pronunciado con certeza. | CAP-2, 6 |
| Tool crea persona y otra completa teléfono | Argumentos, inicio, resultado y mismo ID Twenty vinculados a la conversación. CRM simulado en las pruebas automáticas. | CAP-3 |
| Tool falla, se cancela o tiene resultado incierto | Estado técnico y certeza de negocio separados; recuperar eventos nunca reintenta la escritura del CRM. | CAP-3, 4, 6 |
| Fallo ASR con y sin parcial | Se documenta qué señal expone el SDK; no se declara cobertura completa solo porque el parcial fue emitido como final. | CAP-2, 6 |
| PostgreSQL cae y vuelve | Continúa dentro del límite de journal; replay sincroniza cada evento/proyección una sola vez. | CAP-4 |
| Commit aplicado pero respuesta perdida | Reintento con mismo ID no duplica ni vuelve a ejecutar herramientas. | CAP-3, 4 |
| Corte abrupto sin callback final | Sobreviven eventos con ack durable, queda sesión huérfana/abandonada tras vencer lease y se informa ventana no confirmada. | CAP-1, 4, 6 |
| Proceso corta una línea del journal | Replay conserva líneas confirmadas y señala cola truncada/corrupción, sin inventar eventos. | CAP-4, 6 |
| Cola llena o disco/journal no escribible | No se bloquea indefinidamente el audio ni se descarta en silencio; cierre controlado y captura parcial cuando sea persistible. | CAP-4, 6 |
| Cierre normal y callback repetido | Reporte y finales reconciliados sin duplicados; drenaje limitado y almacenamiento pendiente si no termina. | CAP-1, 4, 6 |
| Dos sesiones concurrentes y dos replays | Diálogos y tool IDs aislados; propietario activo protegido; replay concurrente no duplica proyecciones. | CAP-1, 3, 4 |
| Consulta, exportación y saneamiento | JSON/Markdown muestran texto y tools con advertencias; secretos señuelo, headers, entorno y audio ausentes de todos los destinos. | CAP-5 |
| Purga y replay posterior | No se eliminan sesiones activas ni reaparecen conversaciones purgadas; exportaciones externas se identifican como responsabilidad separada. | CAP-4, 5 |
| Consola y sala LiveKit | Mismo contrato de captura; campos de sala opcionales en consola; sin dependencia Cloud para reporte/persistencia. | CAP-1, 5 |

## Trabajo posterior, en este orden

1. **Prueba del contrato SDK/modelo.** Fixtures y una prueba técnica sintética
   para transcripción tardía/fallida e interrupciones. Resolver o documentar la
   cobertura detectable antes de marcar una sesión como `complete`. Sin escrituras
   reales en Twenty. Una prueba con OpenAI consume la API y deberá reportarse.
2. **Almacenamiento.** Contratos, migraciones, PostgreSQL local de pruebas,
   journal, saneamiento, unicidad, transacciones y recuperación.
3. **Integración del ciclo.** Suscripciones previas al saludo, captura incremental,
   heartbeat/propiedad, cierre y reporte final con timeouts coherentes.
4. **Consulta operativa.** CLI de lista/última/detalle/exportación, recuperación y
   purga explícita; ejemplos de configuración y límites en README.
5. **Verificación.** Unitarias para proyección/saneamiento y pruebas contra
   PostgreSQL real para commits, reinicios y concurrencia. Simular caídas, límites
   y cortes; ejecutar la regresión existente sin alterar las reglas del CRM.

No crear una interfaz web, desplegar Langfuse o telefonía dentro de estos pasos.
La prueba audible requiere una nueva petición de iniciar Anita; modificar archivos
no autoriza encender el micrófono.

## Evidencia y cierre de la implementación futura

- Conservar resultados con datos ficticios, versión SDK/modelo, límites efectivos
  y comandos usados; no adjuntar credenciales ni conversaciones personales a Git.
- Ajustar la prueba que fija `input_audio_transcription=None`; conservar las
  comprobaciones del proveedor directo, ocho tools, saludo y reglas de edición.
- Mostrar consulta tras reinicio y recuperación tras caída de base/proceso;
  medir saturación y efecto del escritor sobre el audio antes de afirmar que es
  apto para un volumen concreto de llamadas.
- No declarar cumplida la aceptación si únicamente se guardó un JSON al colgar,
  si la prueba usó solo mensajes de texto o si las tools se dedujeron del relato
  del modelo. La ruta real de audio necesita su propia comprobación posterior.

## Revisión de esta especificación

Coherencia: seis capacidades con intención y éxito comprobable; restricciones,
no objetivos, supuestos y decisiones pendientes explícitos. Conservación: la
petición de rama/spec antes de código y la decisión de posponer audio están
reflejadas; las limitaciones actuales del SDK y CRM están preservadas.

Este veredicto valida el documento como propuesta revisable; no acredita que la
funcionalidad exista ni que sus pruebas de aceptación hayan pasado.
