# Langfuse local de desarrollo

El montaje usa Langfuse **4.90.0** y seis servicios: web, worker, PostgreSQL,
ClickHouse, Redis y MinIO. Todas las imágenes están fijadas por digest para
ARM64/AMD64. Se deriva del [Compose oficial](https://github.com/langfuse/langfuse/blob/b8bacc5be6d5081f944422e2a8bcd6ce20b2037c/docker-compose.yml).
Se omite AI Gateway porque Anita mantiene inferencia directa con OpenAI.
No se usa como proxy ni se copian claves OpenAI/Twenty a los contenedores.

Solo web/ingestión publica `127.0.0.1:3000`. Los almacenes permanecen en la red
de Compose, en volúmenes exclusivos del proyecto `anita-langfuse`. No comparten
usuarios, claves, bases ni volúmenes con el historial de Anita. La UI requiere
autenticación; las altas públicas están deshabilitadas. Telemetría de producto
Langfuse e in-app agent están desactivados.

## Preparar e iniciar

Desde la raíz del agente, con Docker Desktop activo:

```sh
uv run python -m scripts.langfuse_local init
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml config --quiet
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml up -d
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml ps
```

`init` crea `.env.langfuse.local` con permisos 0600, contraseñas aleatorias y un
par de claves exclusivo. Es idempotente: no reemplaza un archivo existente.
Langfuse [inicializa](https://langfuse.com/self-hosting/administration/headless-initialization)
la organización `anita-local`, proyecto `anita-dev` y usuario en el primer arranque.
Abra **http://localhost:3000** y consulte `LF_USER_EMAIL` / `LF_USER_PASSWORD`
en el archivo privado para iniciar sesión. No copie ese archivo al repositorio.

La descarga y migraciones iniciales pueden tardar varios minutos.
`GET /api/public/health` comprueba web; la aceptación completa exige además
consultar una traza nueva por API/UI. Una respuesta de ingestión no demuestra
que el worker la haya procesado.

La guía [oficial](https://langfuse.com/self-hosting/deployment/docker-compose)
recomienda 4 CPU, 16 GiB y 100 GiB para su VM de prueba. Este Compose aplica
límites de memoria para desarrollo local; no acredita capacidad ni alta
disponibilidad productiva. Si hay OOM, revise recursos Docker y logs antes de
repetir pruebas. No borre volúmenes para corregir falta de memoria.

## Conectar Anita

```sh
uv run python -m scripts.langfuse_local connect-agent
```

Añade a `.env.local` las claves y destino locales, habilita
`ANITA_OBSERVABILITY_ENABLED` y conserva el resto de la configuración.
Rechaza reemplazar valores Langfuse distintos. El comando no inicia Anita,
no abre audio y no importa conversaciones anteriores. La integración se aplica
a conversaciones nuevas al arrancar el agente. Para desactivarla, configure
`ANITA_OBSERVABILITY_ENABLED=false`.

El contenido de Langfuse es una proyección seudonimizada y limitada; PostgreSQL
conserva el historial autorizado. Las referencias CRM siguen siendo enlazables
por quien tenga acceso a Twenty. No comparta enlaces públicos de las trazas.

## Reiniciar y detener

```sh
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml restart
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml stop
docker compose --env-file .env.langfuse.local -f compose.langfuse.yaml up -d
```

Los datos persisten al reiniciar o detener. Conserve también el archivo privado:
regenerar claves/contraseñas con volúmenes existentes no rota las claves de las
bases ni las claves ya registradas en Langfuse. Los logs Docker tienen rotación
10 MB × 3 por contenedor; esto no limita los volúmenes de datos.

## Conservación y borrado separado

Purgar una conversación del historial **no elimina** sus trazas en Langfuse.
Detenga primero el emisor y espere su cierre/flush para evitar una ingestión
tardía. En el proyecto local, filtre por `sessionId = conversation_id`, elimine
las trazas de esa sesión y consulte de nuevo hasta verificar ausencia. La
[API de eliminación](https://langfuse.com/docs/administration/data-deletion)
también permite borrar trazas; use autenticación del proyecto y los IDs
observados. El borrado es asíncrono y los backups/exportaciones conservan su
propio ciclo; no hay transacción entre los destinos.

No hay borrado automático ni backfill en esta entrega. `down -v` destruye todos
los datos del montaje y no debe utilizarse como comando rutinario de reinicio.
El plazo de conservación, aviso, responsables y permisos para producción siguen
pendientes de definición.
