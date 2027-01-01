"""Encrypted, owner-only backup of the current Railway app process environment.

WARNING: these values include BOT_TOKEN, database tokens, session strings, and
other credentials. Plaintext is NEVER written to the server or sent to Telegram.
Only the owner can decrypt using the separately stored ENV_BACKUP_PASSWORD.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from datetime import datetime, timezone
from getpass import getpass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
from typing import Mapping
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LOGGER = logging.getLogger(__name__)
MAGIC = b"RAILWAY_ENV_BACKUP_V1\n"
ITERATIONS = 600_000
IST = ZoneInfo("Asia/Kolkata")
_SEND_LOCK = asyncio.Lock()

# Platform-created values vary after moving Railway projects and should not be
# copied into the next deployment's Variables editor.
_SYSTEM_KEYS = {
    "_", "HOME", "HOSTNAME", "PWD", "OLDPWD", "PATH", "SHELL", "SHLVL", "USER",
    "LOGNAME", "TERM", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "PORT", "TMPDIR",
    "TMP", "TEMP", "VIRTUAL_ENV", "PYTHONPATH", "PYTHONUNBUFFERED",
    "PYTHONDONTWRITEBYTECODE", "PYTHON_VERSION", "PYTHON_PIP_VERSION",
    "PIP_INDEX_URL", "PIP_TRUSTED_HOST", "PIP_ROOT_USER_ACTION",
    "UV_INDEX_URL", "APP_READY_FILE", "APP_RECOVERY_DONE_FILE",
    # NEVER include the key used to decrypt these backups in a backup itself.
    "ENV_BACKUP_PASSWORD", "ENV_BACKUP_PASSPHRASE", "ENV_BACKUP_PRIVATE_KEY",
    "ENV_BACKUP_ENCRYPTION_KEY", "ENV_BACKUP_KEY",
}
_SYSTEM_PREFIXES = ("RAILWAY_", "BASH_FUNC_", "CAAS_")
_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLACEHOLDERS = ("FILL_", "YOUR_", "CHANGE_ME", "REPLACE_ME", "EXAMPLE_")


class EnvBackupError(Exception):
    """A safe-to-log configuration or backup failure (without credential values)."""


def select_service_variables(environ: Mapping[str, str]) -> dict[str, str]:
    """Snapshot actual application environment; never claim it is Railway's API.

    Excludes OS/Railway-generated variables and the decryption passphrase.
    Runtime-only variables from other services are not accessible here.
    """
    result = {}
    for key, value in environ.items():
        if not isinstance(key, str) or not _KEY_PATTERN.fullmatch(key):
            continue
        if key in _SYSTEM_KEYS or key.startswith(_SYSTEM_PREFIXES):
            continue
        if not isinstance(value, str):
            continue
        result[key] = value
    return dict(sorted(result.items()))


def check_password(password: str) -> None:
    if not password or len(password) < 24 or any(
        password.upper().startswith(marker) for marker in _PLACEHOLDERS
    ):
        raise EnvBackupError(
            "ENV_BACKUP_PASSWORD must be a unique 24+ character private passphrase; "
            "placeholders are not accepted. Save a copy outside Railway."
        )


def encrypt_environment(variables: Mapping[str, str], password: str, *, generated_at=None) -> bytes:
    """AES-256-GCM encrypted JSON, PBKDF2-HMAC-SHA256 salted per backup.

    JSON is created only in memory and discarded after encryption. Each backup
    uses an independently random salt and nonce. Header is authenticated AAD.
    """
    check_password(password)
    now = generated_at or datetime.now(timezone.utc)
    payload = json.dumps(
        {
            "format": "railway_service_environment_snapshot",
            "version": 1,
            "generated_at_utc": now.astimezone(timezone.utc).isoformat(),
            "variables": dict(sorted(variables.items())),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(payload) > 4 * 1024 * 1024:
        raise EnvBackupError("Service environment is unexpectedly large; encrypted backup skipped.")
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = json.dumps(
        {
            "v": 1,
            "cipher": "AES-256-GCM",
            "kdf": "PBKDF2-HMAC-SHA256",
            "iterations": ITERATIONS,
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    associated = MAGIC + header + b"\n"
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS, dklen=32)
    return associated + AESGCM(key).encrypt(nonce, payload, associated)


def decrypt_environment(encrypted: bytes, password: str) -> dict:
    """Offline decryption: only run on a device the owner trusts."""
    if not encrypted.startswith(MAGIC):
        raise EnvBackupError("Not a supported Railway encrypted ENV backup.")
    header_raw, delimiter, ciphertext = encrypted[len(MAGIC):].partition(b"\n")
    if not delimiter:
        raise EnvBackupError("Encrypted backup is incomplete.")
    try:
        header = json.loads(header_raw)
        if (header["v"] != 1 or header["cipher"] != "AES-256-GCM"
                or header["kdf"] != "PBKDF2-HMAC-SHA256"
                or not 200_000 <= int(header["iterations"]) <= 2_000_000):
            raise EnvBackupError("Unsupported ENV encryption format.")
        salt = base64.b64decode(header["salt"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
        if len(salt) != 16 or len(nonce) != 12:
            raise EnvBackupError("Invalid encrypted backup metadata.")
        key = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(header["iterations"]), dklen=32
        )
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, MAGIC + header_raw + b"\n")
        data = json.loads(plaintext)
    except (InvalidTag, ValueError, KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise EnvBackupError("Wrong passphrase, corrupted backup, or unsupported format.") from None
    if (data.get("version") != 1 or data.get("format") != "railway_service_environment_snapshot"
            or not isinstance(data.get("variables"), dict)):
        raise EnvBackupError("Decrypted payload is not an ENV backup.")
    return data


def render_dotenv(variables: Mapping[str, str]) -> str:
    """Copy-paste-safe key=value lines. Always review before Railway import."""
    output = []
    for key, value in sorted(variables.items()):
        if not _KEY_PATTERN.fullmatch(key) or not isinstance(value, str):
            continue
        # JSON quoting escapes newlines, quotation marks and backslashes.
        output.append(f"{key}={json.dumps(value, ensure_ascii=False)}")
    return "\n".join(output) + "\n"


def _atomic_write(path: Path, blob: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp." + secrets.token_hex(8))
    fd = os.open(str(temp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        os.chmod(path, 0o600)
    finally:
        temp.unlink(missing_ok=True)


def _last_sent_day(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return str(obj.get("last_successful_day_ist") or "")
    except (OSError, ValueError):
        LOGGER.warning("Encrypted ENV daily delivery marker cannot be read; retrying safely")
        return None


def _retire_old_env_backups(folder: Path, keep: int) -> int:
    """Delete old encrypted snapshots by known generated name only."""
    if folder.is_symlink() or not folder.is_dir():
        return 0
    files = sorted(
        (path for path in folder.glob("railway_env_????-??-??.env.aes")
         if path.is_file() and not path.is_symlink()),
        key=lambda path: path.name, reverse=True,
    )
    removed = 0
    for older in files[max(2, keep):]:
        try:
            older.unlink()
            removed += 1
        except OSError:
            LOGGER.warning("Could not prune an old encrypted ENV archive")
    return removed


def prune_old_env_backups(data_dir: str | Path, *, keep: int = 2) -> int:
    """Public cleanup entrypoint for Railway startup and scheduled backups."""
    return _retire_old_env_backups(Path(data_dir) / 'database_backups', keep)


async def send_env_backup(
    bot,
    admin_chat_id: int,
    data_dir: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
    now: datetime | None = None,
    force: bool = False,
) -> str:
    """Send once per IST calendar day, only after a successful local DB backup.

    Returns 'sent', 'already_sent', or 'disabled'. Raises on failure so next
    regular database backup will retry. Logs never contain plaintext values.
    """
    env = os.environ if environ is None else environ
    if str(env.get("ENV_BACKUP_ENABLED", "0")).lower() not in {"1", "true", "on", "yes"}:
        return "disabled"
    if int(admin_chat_id or 0) <= 0:
        raise EnvBackupError("ENV backup requires a private numeric ADMIN_CHAT_ID.")
    password = env.get("ENV_BACKUP_PASSWORD", "")
    check_password(password)
    when = now or datetime.now(timezone.utc)
    if when.tzinfo is None:
        raise EnvBackupError("Backup timestamp must include a timezone.")
    today = when.astimezone(IST).date().isoformat()
    backups = Path(data_dir) / "database_backups"
    state_path = Path(data_dir) / ".railway_env_backup_last_sent.json"

    async with _SEND_LOCK:
        if not force and _last_sent_day(state_path) == today:
            return "already_sent"
        variables = select_service_variables(env)
        if not variables:
            raise EnvBackupError("No application ENV variables visible to this process.")
        file_path = backups / f"railway_env_{today}.env.aes"
        encoded = encrypt_environment(variables, password, generated_at=when)
        _atomic_write(file_path, encoded)
        with file_path.open("rb") as encrypted_file:
            await bot.send_document(
                chat_id=int(admin_chat_id),
                document=encrypted_file,
                caption=(
                    "RAILWAY ENV BACKUP (ENCRYPTED)\n"
                    f"Date (IST): {today}\n"
                    f"Variables: {len(variables)}\n"
                    "Sent with your database backup. Password is NOT inside this file. "
                    "Keep the separate passphrase offline."
                ),
            )
        state = {
            "last_successful_day_ist": today,
            "last_successful_utc": when.astimezone(timezone.utc).isoformat(),
            "filename": file_path.name,
            "variable_count": len(variables),
        }
        _atomic_write(state_path, json.dumps(state, separators=(",", ":")).encode("utf-8"))
        try:
            keep = min(365, max(2, int(env.get("ENV_BACKUP_KEEP", "2"))))
        except ValueError:
            keep = 2
        _retire_old_env_backups(backups, keep)
        LOGGER.info("Encrypted ENV backup delivered privately: %d variables", len(variables))
        return "sent"


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Offline decrypt of AES-GCM Railway ENV backup")
    sub = parser.add_subparsers(dest="command", required=True)
    dec = sub.add_parser("decrypt", help="Decrypt with your private backup password")
    dec.add_argument("encrypted_file", help="The .env.aes document delivered privately by Telegram")
    dec.add_argument("--output", help="Plaintext .env output path (sensitive; do not share)", required=True)
    args = parser.parse_args()
    if args.command == "decrypt":
        password = getpass("Private ENV backup password: ")
        target = Path(args.output)
        if target.exists():
            parser.error("Output already exists; choose a new filename to avoid overwriting secrets")
        try:
            restored = decrypt_environment(Path(args.encrypted_file).read_bytes(), password)
            _atomic_write(target, render_dotenv(restored["variables"]).encode("utf-8"))
            print(f"Decrypted {len(restored['variables'])} variables to {target}. Protect and review this file.")
            return 0
        except (EnvBackupError, OSError) as exc:
            print(f"Cannot decrypt: {type(exc).__name__}; confirm the passphrase and file integrity")
            return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
