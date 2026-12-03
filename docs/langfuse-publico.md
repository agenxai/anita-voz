# Langfuse público con usuarios autorizados

El addon conserva Compose base, usuarios, secretos, datos y puertos privados.
UI: `https://langfuse.agenxai.co`. Audio: `https://langfuse-media.agenxai.co`,
solo objetos `/langfuse/media/` firmados temporalmente. Las firmas son credenciales
portadoras: no copiarlas a tickets, logs ni capturas. Registro público desactivado.
La ingesta OTel/legacy permanece privada; la API de lectura conserva autenticación
Langfuse. No habilitar proyectos/trazas compartidos públicamente.

## Preparación y activación

Ejecutar desde el proyecto con su Python/uv. El implementador no aplica infraestructura.
El principal revisa y usa `python -m scripts.langfuse_publico plan`, después
`render --directory /etc/anita-voz` y `validate --directory /etc/anita-voz` en el VPS
con código `/opt/anita-voz`. No copiar `.env` del Mac. `dns-apply --provider-env`
recibe una ruta privada0600 ya configurada para el cliente proveedor existente;
solo usa Cloudflare y los dos nombres fijos, sin acciones Twilio. Detecta colisiones
en ambos nombres antes de escribir y guarda namespace/IDs e intención durable.
`apply` requiere Linux root amd64, directorio canónico y unidades/recursos propios.

El gateway NGINX fijado conecta únicamente las redes del piloto y `root_default`;
no publica puertos host, monta socket Docker o recibe secretos. Corre como101:101,
con raíz de solo lectura, tmpfs y logs desactivados. `nginx -t` y Compose efectivo
se validan antes del corte. El archivo nginx.conf no contiene secretos y es0644;
inventarios, snapshots y demás configuración quedan0600.

El corte y renovación de certificado comparten coordinador exclusivo. El gate se
crea con O_EXCL y propiedad por inode; un gate ajeno bloquea la operación. Las
admisiones/streams previos conservan leases compartidos hasta terminar, incluso
antes de existir una fila en DB. Nuevas admisiones fallan con gate activo. No se
interrumpe una sesión ya admitida. También se revisan llamadas/entregas DB, salas
nativas y conexiones establecidas del proxy3006 durante20s: copiar archivos no
instrumenta retroactivamente al runtime anterior. El timeout conserva gate y no
fuerza terminaciones. No borrar archivos `.admissions`/`.maintenance`: su inode
es parte de la coordinación. Los crea el propietario del directorio de datos.

Solo se recargan web/worker de Langfuse y publicador, después de idle. Readiness
exige web sana y respuesta HTTP real atravesando gateway→Langfuse antes de retirar
gate. No reiniciar Traefik, agente, Server, SIP o Egress por esta publicación.
Reaplicar el instalador privado conserva el overlay habilitado; ausencia, drift o
estado de habilitación incompleto falla explícitamente.

## Rollback y fallos

`rollback` espera con el mismo gate/coordinador. Restaura del snapshot únicamente
las variables modificadas del runtime, recarga URLs privadas primero y después
retira exclusivamente el gateway. Conserva datos, usuarios, volúmenes y claves.
`dns-rollback --provider-env ...` retira únicamente los dos registros propios;
se niega a tocar registros con drift o propietario diferente. No restaura una
zona completa ni cambia telefonía. Si falla apply, intenta restaurar el estado
anterior; un fallo mantiene gate para investigación. Un gate persistente requiere
verificar procesos, llamadas, entregas y titular antes de recuperación manual.
No asumir que un fallo parcial quedó reparado porque el comando terminó.

## Aceptación del principal

Comprobar TLS ambos hosts, login y denegación anónima, registro deshabilitado,
conversación/tools existentes, audio anterior firmado con Range/hash idénticos,
firma alterada/expirada/sin firma, listado/DELETE/prefijos y CORS ajenos denegados.
Verificar PUT firmado y entrega nueva normal con misma raíz/padre/session; conservar
solo evidencia sin diálogo ni credenciales. Comparar procesos y puertos del piloto
antes/después, reaplicación y rollback scoped. `nginx -t` o mocks no acreditan
seguridad real de red, firma S3 ni autenticación. No hacer pruebas de carga.


## Estado verificado

Operativo desde Internet con login existente, conversación/tools y audio
anterior/nuevo. Certificados válidos en ambos hosts, bucket privado y registro
público desactivado. Rollback y reaplicación reales comprobados; telefonía y
almacenes conservan sus procesos. Evidencia saneada en `verificaciones/README.md`;
reportes originales privados e ignorados.
