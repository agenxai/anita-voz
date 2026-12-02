"""Credenciales exclusivas del montaje local; nunca imprime secretos."""

import argparse
import os
import secrets
import re
import tempfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".env.langfuse.local"


def initialize(path: Path = LOCAL) -> bool:
    """No sobreescribe credenciales: los volúmenes ya pueden depender de ellas."""
    values = {key: secrets.token_hex(32) for key in (
        "LF_POSTGRES_PASSWORD", "LF_REDIS_PASSWORD", "LF_CLICKHOUSE_PASSWORD",
        "LF_MINIO_PASSWORD", "LF_SALT", "LF_ENCRYPTION_KEY", "LF_NEXTAUTH_SECRET",
        "LF_USER_PASSWORD",
    )}
    values.update(LF_USER_EMAIL="operador@anita.local",
                  LANGFUSE_PUBLIC_KEY="pk-lf-" + secrets.token_hex(16),
                  LANGFUSE_SECRET_KEY="sk-lf-" + secrets.token_hex(32))
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("El archivo existente debe ser regular, privado (0600).")
        return False
    with os.fdopen(fd, "w") as file:
        file.write("# Generado para Anita local. No versionar ni regenerar sobre volúmenes existentes.\n")
        file.writelines(f"{key}={value}\n" for key, value in values.items())
        file.flush()
        os.fsync(file.fileno())
    return True


def connect_agent(source: Path = LOCAL, destination: Path = ROOT / ".env.local") -> None:
    """Añade solo claves nuevas; rechaza reemplazar otra instalación de Langfuse."""
    if source.is_symlink() or not source.is_file() or source.stat().st_mode & 0o077:
        raise ValueError("El archivo de credenciales debe ser privado (0600).")
    source_values = dotenv_values(source)
    additions = {
        "ANITA_OBSERVABILITY_ENABLED": "true", "LANGFUSE_BASE_URL": "http://localhost:3000",
        "LANGFUSE_PUBLIC_KEY": source_values["LANGFUSE_PUBLIC_KEY"],
        "LANGFUSE_SECRET_KEY": source_values["LANGFUSE_SECRET_KEY"],
        "LANGFUSE_PROJECT_ID": "anita-dev",
    }
    if destination.is_symlink():
        raise ValueError("El archivo destino no puede ser un enlace simbólico.")
    existing = dotenv_values(destination) if destination.exists() else {}
    defaults = {'ANITA_OBSERVABILITY_ENABLED': ('false', ''),
                'LANGFUSE_BASE_URL': ('http://127.0.0.1:3000', ''),
                'LANGFUSE_PUBLIC_KEY': ('',), 'LANGFUSE_SECRET_KEY': ('',),
                'LANGFUSE_PROJECT_ID': ('',)}
    for key, value in additions.items():
        if key in existing and existing[key] != value and existing[key] not in defaults[key]:
            raise ValueError(f"Revisa {key}: ya existe otro valor; no se ha modificado el archivo.")
    original = destination.read_text() if destination.exists() else ''
    lines, written = [], set()
    for line in original.splitlines():
        match = re.match(r'\s*(?:export\s+)?([A-Z_]+)\s*=', line)
        key = match.group(1) if match else None
        if key in additions:
            if key not in written:
                lines.append(f'{key}={additions[key]}')
                written.add(key)
        else:
            lines.append(line)
    for key, value in additions.items():
        if key not in written:
            lines.append(f'{key}={value}')
    fd, temporary = tempfile.mkstemp(prefix='.env.anita-tmp-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w') as file:
            os.fchmod(file.fileno(), 0o600)
            file.write('\n'.join(lines) + '\n')
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "connect-agent"))
    args = parser.parse_args()
    try:
        if args.command == "init":
            created = initialize()
            print("Credenciales locales creadas." if created else "Se conservan las credenciales existentes.")
            print("Archivo privado: .env.langfuse.local; acceso UI: LF_USER_EMAIL / LF_USER_PASSWORD.")
        else:
            connect_agent()
            print("Anita configurada en .env.local; no se inició audio ni se exportó historial previo.")
    except (OSError, ValueError, KeyError):
        parser.exit(1, "No se pudo preparar la configuración local; revisa archivos y permisos sin regenerar secretos.\n")


if __name__ == "__main__":
    main()
