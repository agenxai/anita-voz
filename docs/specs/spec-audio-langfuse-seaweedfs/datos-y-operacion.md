# Datos, acceso y operación local

## Audio original y texto redactado

El audio conserva la voz y lo dicho: nombres, teléfonos, correos y otros datos
pueden escucharse aunque aparezcan ocultos en Messages. El redactor de texto
actual no procesa audio. La aprobación de esta propuesta habilita desarrollar
esa captura original privada; no equivale a aceptar grabación productiva ni a
anunciar audio anonimizado.

La grabación queda desactivada por defecto y se activa explícitamente en las
pruebas locales. El comando muestra ese estado antes de abrir dispositivos. No
se inicia micrófono por editar archivos, instalar Docker o ejecutar migraciones.
Las pruebas automáticas usan audio ficticio y CRM simulado. La prueba humana
posterior se inicia solo cuando el usuario la pida, informando que se grabará.

## Datos y ubicaciones permitidas

| Dato | Ubicación y tratamiento |
| --- | --- |
| Audio original | Archivo privado local durante captura/pendiente y bucket privado de medios de Langfuse en SeaweedFS después. Sin terceros de almacenamiento. |
| JSON de reporte que genera `--record` | Copia adicional potencialmente sin redacción. Permisos privados desde su creación; no exportarlo a Langfuse ni Git. Tras reconciliar los campos necesarios, eliminarlo junto con el spool según la política local. |
| Manifiesto | Solo IDs, rutas relativas confinadas, estados, hash/tamaño, tiempos y diagnósticos enumerados. Sin diálogo, contacto ni URLs firmadas. |
| PostgreSQL del historial | Referencias tipadas, nunca bytes. El saneador actual bloquea claves `audio`/`frames`; no quitar esa protección global. Usar un contrato específico `recording` para referencias permitidas. |
| Langfuse | Token de medios y metadata técnica en `anita.recording`; texto/tools mantienen la política de redacción actual. La excepción de medios no permite base64, URLs arbitrarias ni objetos de reporte crudos. |
| Logs/evidencias versionadas | Estados, conteos e IDs ficticios. No grabaciones humanas, claves, transcripción, argumentos reales ni URLs de acceso. |

Archivos 0600, directorios 0700 y umask restrictiva antes de que escriba el SDK;
no corregir permisos solo al final. Rutas confinadas, sin seguir symlinks ni
aceptar rutas arbitrarias de un manifiesto alterado. Mantener las carpetas de
grabaciones/reportes ignoradas. El CLI y los diagnósticos nunca imprimen URLs
firmadas, encabezados de autorización ni secretos de configuración.

## Acceso

UI Langfuse autenticada; S3 exige firma, bucket sin lectura/listado anónimo.
Solo loopback para UI y S3 en desarrollo. CORS restringe navegadores pero no es
un mecanismo de autenticación. Probar denegación sin firma, con firma inválida
y con firma caducada; probar reproducción autorizada y búsquedas parciales
Range. Una URL firmada es un acceso temporal para quien la posea: no compartirla
ni guardarla como referencia permanente. Propuesta de vigencia: 15 minutos,
con renovación por Langfuse al volver a abrir la vista; verificar soporte en la
versión instalada. No exigir login al bucket para cada GET firmado.

No hay garantía de cifrado en reposo por usar Docker. Los volúmenes y respaldos
dependen de la protección del Mac. La habilitación en un servidor externo exige
TLS, responsables y políticas de acceso/retención antes de exponerlo.

## Límites y conservación propuestos para desarrollo

- Captura: una sesión simultánea, 30 minutos / 100 MiB por archivo; spool total
  1 GiB con 512 MiB de margen libre. Límites configurables y documentados.
- No hay purga automática de archivos pendientes/fallidos en esta versión.
  Llegar al límite bloquea nuevas grabaciones y muestra cómo resolverlo.
- Copia local: purgar explícitamente tras comprobar hash, subida y reproducción.
  El comando informa si el archivo tiene una única copia verificada.
- Objetos ya subidos: sin borrado automático por edad en esta primera entrega.
  El manual debe mostrar tamaño acumulado, purga por grabación y efectos sobre
  Langfuse. Esto no es una política productiva aprobada.

## Purga y reintentos

La purga crea primero un tombstone durable, cancela/adquiere el trabajo activo
y elimina el archivo/reporte local. No permite que un procesador antiguo vuelva
a publicar. Después retira la referencia y elimina el objeto remoto mediante
mecanismos compatibles comprobados. Si Langfuse deduplica un medio usado por
varias referencias, comprobarlas: no borrar un objeto compartido a ciegas.
Si la API obliga a eliminar la traza completa para un borrado coherente, mostrar
y documentar ese alcance antes de ejecutar; no sustituirlo silenciosamente.

El estado sigue pendiente si una parte falla. Verificar ausencia remota y que
URLs previamente emitidas dejan de resolver tras eliminar el objeto. Restaurar
un respaldo no debe reactivar tareas tombstonadas sin reconciliación.

La purga de historial PostgreSQL existente no se presenta como borrado global.
Documentar orden de cancelación, grabación, traza/historial y respaldo. Ningún
borrado real se ejecuta como parte de las pruebas: usar objetos ficticios en
entorno aislado. La migración conserva el MinIO original para rollback; es una
copia adicional que también deberá incluirse en un borrado definitivo posterior.
