# Plan de validación y revisión independiente

Estado: pendiente; no se han ejecutado estas pruebas ni implementado grabación.
El implementador aporta evidencia y el agente principal reproduce los criterios
esenciales con procesos/datos propios. No se acepta solo «tests verdes» ni una
respuesta 2xx. No utilizar conversaciones humanas antiguas para la verificación.

## Puertas de trabajo

1. **Aprobar la spec.** Hasta entonces solo rama, documentos y comprobaciones de
   consistencia. No subagente implementador, dependencias, despliegue ni audio.
2. **SP-1 aislado.** Resolver captura pública, cierre, límites, endpoint firmado,
   API/token, publicación posterior y reproductor OSS. Registrar versiones,
   decisión del grabador y riesgos observados. Corregir incompatibilidades antes
   de extender el código o migrar los datos locales.
3. **Implementar y revisar.** Subagente implementa; principal inspecciona diff y
   pruebas, reproduce fallos, devuelve hallazgos y repite hasta resolverlos.
4. **Ensayar migración y rollback** en volúmenes/puertos propios; después
   migración local con respaldo y verificación completa de objetos anteriores.
5. **Comprobar UI y audio sintético** en el montaje final; dejar guía concreta
   de dónde abrir el reproductor. Solo después ofrecer la llamada humana.
6. **Aceptación humana posterior.** El usuario pide el arranque; se informa
   grabación, se listan dispositivos, se habla y se cuelga cuando lo solicite.
   Verificar escucha desde Langfuse, IDs y cierre del micrófono. Nunca dar esta
   prueba por realizada con una muestra sintética.

## Matriz mínima de aceptación

| ID / capacidades | Prueba independiente y resultado esperado |
| --- | --- |
| V-01 / CAP-1 | Audio ficticio determinista diferente por canal, con saludo, silencios y duración conocida. Decodificar archivo: canales correctos, señales esperadas, orden y offsets con error máximo de 250 ms en el fixture controlado. Comparar duración de audio, no solo duración del reporte; no extrapolar esa tolerancia a recepción acústica humana. |
| V-02 / CAP-1 | Interrumpir a Anita a mitad de reproducción. No presentar la cola generada pero nunca reproducida como escuchada. Contrastar el punto de corte y el evento de interrupción; reconocer incertidumbre del dispositivo. |
| V-03 / CAP-1,3 | SIGKILL durante captura, contenedor truncado, encoder fallido y falta de reporte. Nuevo proceso descubre archivo/manifiesto, preserva lo recuperable y marca parcial/fallido/unknown; nunca completo por defecto. |
| V-04 / CAP-1,3,5 | Encoder lento, cola saturada, disco sin espacio, spool lleno, duración/tamaño máximos y timeout de cierre. Medir memoria/lag/cierre y verificar límites; pérdida siempre visible, sin crecimiento indefinido ni bloquear tools/historial. Una cola nativa no acotada no pasa por omitir el escenario. |
| V-05 / CAP-2,6 | Realtime real con audio ficticio y CRM en memoria: incluir alta y actualización sobre el mismo contacto, relacionar call IDs con historial. API/UI muestran misma sesión/traza, Messages con ambos lados/tools/inputs y un SPAN de grabación reproducible. No duplicar generaciones, tools ni tokens. |
| V-06 / CAP-2 | Dos conversaciones concurrentes o sucesivas en proceso reutilizado: archivos, tokens, trace IDs y parent IDs no se cruzan. Archivo no puede publicarse en otra sesión modificando solo un campo inconsistente del manifiesto. |
| V-07 / CAP-2,3 | Interrumpir tras pedir media ID, durante PUT, después de PUT y después de publicar antes de ack local. Reiniciar y reintentar; mismos IDs y un solo recurso lógico tras dedupe eventual. Verificar contenido descargado por hash. |
| V-08 / CAP-3 | Langfuse caído, SeaweedFS caído, timeout, credenciales incorrectas y URL vencida. Charla/historial no dependen del upload; archivo pendiente durable, diagnóstico sin secretos y límites de reintentos cumplidos. Recuperar desde otro proceso con traza original disponible. |
| V-09 / CAP-3,5 | Traza ausente o borrada, tombstone previo y procesador con lease vencido. No recrear raíz ni revivir una grabación purgada; estado missing_trace/cancelled visible. Dos procesadores no toman la misma tarea a la vez. |
| V-10 / CAP-4 | Fixture S3 con paginación, objetos binarios, metadata y prefijos existentes. Migrar; inventario y hashes completos idénticos. Diferencia deliberada aborta corte. Reinicio conserva objetos y consulta de trazas previas. |
| V-11 / CAP-4 | Rollback ensayado antes y después de nuevos objetos en destino; conservación de escrituras nuevas y bases. No comandos destructivos de volúmenes ni regeneración de credenciales existentes. |
| V-12 / CAP-5 | GET/listado sin firma denegados; firma inválida/vencida denegadas. UI autenticada obtiene reproducción y Range con CORS correcto desde navegador del Mac. Sin exposición en interfaces externas ni puertos administrativos. |
| V-13 / CAP-5 | Señuelos PII/secretos en diálogo, errores, rutas y reporte. Audio original solo en destinos autorizados; texto sigue redactado. Capturar payload completo OTLP/HTTP/logs/manifiesto para confirmar ausencia de bytes, base64, URLs firmadas y secretos fuera de PUT autorizado. |
| V-14 / CAP-5 | Purga completa e interrumpida, trabajo simultáneo y medio deduplicado compartido. Tombstone impide resurrección y se comprueba ausencia del objeto cuando corresponde. Datos de otras conversaciones permanecen. |
| V-15 / CAP-6 | Llamada humana posterior: reproducción de usuario y Anita desde UI, correlación contra PostgreSQL fresco, archivo privado, storage verificado y ningún proceso/dispositivo de audio vivo al colgar. Requiere petición del usuario. |

## Regresión y evidencia

Ejecutar la suite existente con PostgreSQL aislado y las pruebas nuevas del
flujo; comprobar que no haya skips ocultando integraciones requeridas. Verificar
lock/dependencias, configuración Compose sin imprimir secretos, compilación,
diff y escaneo de credenciales. No modificar prompt, ocho schemas o reglas CRM
para hacer pasar las pruebas de audio. No escribir en Twenty real.

Evidencias privadas ignoradas en `verificaciones/`: IDs ficticios, inventario/hash,
tiempos y límites medidos, códigos de estado, capturas de UI y archivos de audio
ficticio. Evidencia saneada versionada en documentación, sin transcripción ni
grabaciones humanas. Distinguir comprobación automática, escucha sintética y
prueba humana. Un screenshot del reproductor no acredita que haya sonido:
decodificar/contrastar archivo y confirmar reproducción efectiva en navegador.

Cerrar la entrega técnica solo al cumplir CAP-1…CAP-6 y resolver hallazgos del
principal. Si queda pendiente la llamada humana, decirlo expresamente; no marcar
esa aceptación como realizada. PR hacia `develop` manteniendo la dependencia
del PR #4 visible hasta que se integre.
