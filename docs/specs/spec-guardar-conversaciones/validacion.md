# Validación del historial de conversaciones

Implementación autorizada el 30 de noviembre de 2026, después de preparar la
spec. Desarrollo delegado a GPT-6.1 Sol y pruebas independientes del agente
principal. Las pruebas automáticas usaron datos ficticios, sin dispositivos ni
escrituras Twenty. Después el usuario autorizó una conversación humana con el
CRM conectado; su resultado adicional se describe abajo, sin versionar el diálogo.

## Resultado comprobado

| Prueba | Resultado y alcance |
|---|---|
| Suite completa | **95 pruebas correctas, sin omisiones**, con PostgreSQL 17 aislado; incluye regresión del CRM y ensamblaje. |
| Audio sintético real | **10/10 comprobaciones** con el agente, OpenAI Realtime y ASR reales; entrada WAV local y salida silenciosa, sin dispositivos. |
| Consulta posterior | Nuevo proceso CLI recuperó 6 turnos y 4 tools de la conversación sintética, sin duplicación de items; cierre `closed`, captura `unknown`. |
| Caída DB y SIGKILL | **9/9 comprobaciones**: journal durable durante caída, eventos anteriores y posteriores recuperados, propietario muerto abandonado, replay idempotente y purga sin resurrección. |
| Desarrollo local | Compose propio, migración correcta y consultas de base vacía; volumen y credenciales locales separados de Twenty. |
| Prueba humana posterior | **34 turnos y 343 eventos**, cuatro tools y dos respuestas interrumpidas; cierre `closed/synced`, reporte final disponible, sin pendientes ni duplicados. |
| Revisión | Tres lentes de revisión; 19 hallazgos corregidos y comprobados mediante regresiones antes del commit. |

La captura `unknown` es deliberada: el SDK 1.8.13 puede exponer un parcial ASR
fallido como final sin señal pública distinguible. El contrato no certifica
cobertura acústica perfecta. Un hueco conocido se conserva como `partial`.

## Matriz de aceptación

| Caso | Evidencia | Capacidad |
|---|---|---|
| Saludo y varios turnos | Audio sintético real y lectura desde nuevo proceso: usuario y asistente persistidos. | CAP-1, 2, 5 |
| Transcripción tardía y finales repetidos | Eventos públicos del SDK, proyección PG por item y orden de habla; revisiones sin duplicar el turno. | CAP-2, 4 |
| Interrupción | Contrato público con `interrupted=True` y reproducción incierta; además dos respuestas interrumpidas persistidas durante la prueba humana. | CAP-2, 6 |
| Alta y teléfono tardío | Audio real al modelo: crear empresa/persona/oportunidad y actualizar la misma persona en CRM simulado; cuatro ejecuciones persistidas. | CAP-3 |
| Error/cancelación/resultado incierto | Contrato de tool phases, reconciliación y pruebas de recuperación; negocio incierto no aparece como éxito. | CAP-3, 4, 6 |
| Fallo ASR | Fixture de la superficie pública indistinguible y timeout observable; `unknown` por defecto, `partial` ante huecos conocidos. | CAP-2, 6 |
| Caída DB y commit incierto | PostgreSQL real, respuesta de commit simulada perdida y prueba independiente con base detenida. | CAP-3, 4 |
| Corte abrupto | Proceso hijo terminado con SIGKILL: journal sobreviviente recuperado; abandono exige PID local comprobado muerto. | CAP-1, 4, 6 |
| Journal cortado/corrupto/short write | Prefijo durable conservado, rollback del short write, formato/identidad/secuencia validados, corrupción visible sin compactación destructiva. | CAP-4, 6 |
| Cola o disco saturados | Límites pequeños y fallos inyectados; cierre solicitado, estado parcial y marcador durable cuando el disco permite escribir. | CAP-4, 6 |
| Cierre repetido, cancelado o vencido | Tarea de cierre compartida; no se libera lock mientras trabaja el hilo; timeout deja marcador parcial. | CAP-1, 4, 6 |
| Sesiones/replays concurrentes | IDs aislados, locks de propietario y transacciones idempotentes; propietario remoto no se declara muerto. | CAP-1, 3, 4 |
| Consulta durante escritura | Snapshot PG consistente ante commit concurrente. | CAP-5 |
| Exportación/saneamiento | IDs/fechas UTC, eventos completos y advertencias; secretos señuelo excluidos, permisos 0600 y sin sobrescritura. | CAP-5 |
| Purga | Confirmación y UTC obligatorios, activas protegidas; restaurar journal antiguo no resucita conversación purgada. | CAP-4, 5 |
| Inicio con DB inicialmente caída | Migración diferida al volver la conectividad; errores DDL/configuración no se absorben como simples cortes de red. | CAP-1, 4 |
| Ensamblaje y preparación cancelada | Eventos públicos de AgentSession con repositorio simulado, entrypoint real y fallos de saludo/reconciliación: sesión, escritor, lock y pool se limpian. | CAP-1, 6 |

## Cómo repetir

Suite sin proveedores ni dispositivos; las pruebas PG requieren base exclusiva y
se omiten si no se configura su URL:

```bash
HISTORY_TEST_DATABASE_URL=postgresql://USUARIO:CLAVE@127.0.0.1:PUERTO/BASE_AISLADA uv run python -m unittest discover -s tests -v
```

El guion de audio consume OpenAI. Requiere dos WAV mono PCM16 a 24 kHz: solicitud
comercial de Ana Prueba / PRUEBA Finca Voz Historial con negativa inicial de
contacto, y después teléfono ficticio `+12025550142`. Los archivos se sintetizaron
localmente con la voz Paulina de macOS; no se grabó a una persona.

```bash
HISTORY_TEST_DATABASE_URL=postgresql://USUARIO:CLAVE@127.0.0.1:PUERTO/BASE_AISLADA uv run python -m scripts.probar_historial_audio --solicitud /ruta/solicitud.wav --telefono /ruta/telefono.wav --journal /ruta/pruebas/journal --resultado verificaciones/historial-audio-independiente.json
```

Los reportes `historial-audio-independiente.json`,
`historial-consulta-independiente.json` y `historial-fallos-independiente.json`
quedan ignorados en `verificaciones/`. La conversación de audio final fue
`e4bde1bb-b803-4fcd-a637-fa65d518d0fc`. El README de verificaciones conserva el
contexto y comandos; no se versionan transcripciones, WAV o claves.

## Límites y trabajo pendiente

- No se probó una sala LiveKit real, SIP ni llamada telefónica. El harness de
  audio no genera un reporte JobContext; el callback y su fallback se verifican
  por tests de ensamblaje. No acreditar telefonía por estas pruebas.
- Se realizó una conversación humana e inspección de sus transcripciones y tools.
  La escucha de acento y naturalidad no tiene una evaluación sistemática de calidad.
- Al colgar, la consola legacy del SDK emitió `Event loop is closed` en callbacks
  sounddevice y dejó el proceso abierto. Se comprobó primero cierre durable con
  reporte final y luego se terminó el proceso. Es una incidencia de liberación de
  audio a corregir; no se perdió el historial observado.
- No se midió carga concurrente, latencia de audio ni capacidad productiva.
  Saturación y disco se verificaron con límites/fallos inyectados.
- Retención, acceso, aviso al interlocutor y servidor definitivos siguen pendientes
  antes del uso productivo con personas reales. No hay borrado automático.
- No se recupera memoria entre llamadas ni se graba audio. Perder simultáneamente
  DB y volumen local queda fuera del contrato.

## Validación del documento

**Coherencia:** las seis CAP mantienen intención y éxito comprobable; diseño,
implementación y alcance de la evidencia coinciden. Las pruebas sintéticas no se
presentan como validación de telefonía o de volumen productivo.

**Conservación:** se respetaron rama y spec antes de código, autorización posterior
con GPT-6.1 Sol, texto y tools con audio después, modelo/voz/prompt y reglas CRM.
El límite ASR, incertidumbre de reproducción y ausencia de memoria entre llamadas
siguen explícitos.
