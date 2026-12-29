"""Copy accounts, clips and cards from the Docker version: `./start.sh --import-docker`.

Reads the Postgres and MinIO containers of the compose project in this folder, and stops the
Docker version afterwards. Its data stays in the Docker volumes, untouched.
"""

import asyncio
import os
import subprocess
import sys
import time

from app.local import BACKEND, configure, database, home, migrate, with_driver

ROOT = BACKEND.parent


class ImportFailedError(Exception):
    pass


def _compose(*args: str) -> bytes:
    done = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, check=False)  # noqa: S603, S607
    if done.returncode != 0:
        raise ImportFailedError(done.stderr.decode(errors="replace").strip())
    return done.stdout


def _dotenv() -> dict[str, str]:
    lines = (ROOT / ".env").read_text().splitlines()
    pairs = (line.partition("=") for line in lines if "=" in line and not line.startswith("#"))
    return {key.strip(): value.strip() for key, _, value in pairs}


def _psql(uri: str, *args: str, script: bytes | None = None) -> str:
    from pixeltable_pgserver.utils import POSTGRES_VERSIONS, TARGET_POSTGRES_VERSION

    psql = POSTGRES_VERSIONS[TARGET_POSTGRES_VERSION] / "psql"
    command = [str(psql), uri, "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1", *args]
    done = subprocess.run(command, input=script, capture_output=True, check=False)  # noqa: S603
    if done.returncode != 0:
        raise ImportFailedError(done.stderr.decode(errors="replace").strip())
    return done.stdout.decode().strip()


# Clips that were not finished start again, now without Docker.
RESTART_UNFINISHED = """
DELETE FROM jobs WHERE clip_id IN (SELECT id FROM clips WHERE status <> 'done');
UPDATE clips SET status = 'queued', stage = 'queued', progress = 0, error = NULL, attempts = 1
    WHERE status <> 'done';
INSERT INTO jobs (id, clip_id, kind, idempotency_key, status)
    SELECT gen_random_uuid(), id, 'process', 'clip:' || id || ':1', 'queued'
    FROM clips WHERE status <> 'done';
"""


def load_dump(uri: str, dump: bytes) -> None:
    """Replace the contents of the (still unused) local database, all or nothing."""
    tables = _psql(
        uri,
        "-c",
        "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'",
    )
    # Newer versions of pg_dump add \restrict lines, which only an equally new psql accepts.
    data = b"\n".join(
        line for line in dump.split(b"\n") if not line.startswith((b"\\restrict", b"\\unrestrict"))
    )
    # In replica mode the order of the tables doesn't matter for their foreign keys.
    script = b"SET session_replication_role = replica;\n"
    script += f"TRUNCATE {tables};\n".encode() + data
    script += b"\nSET search_path = public;\n" + RESTART_UNFINISHED.encode()
    _psql(uri, "--single-transaction", "-f", "-", script=script)


def _version(revision: bytes | str) -> str:
    return (revision.decode() if isinstance(revision, bytes) else revision).strip()


async def _copy_media(env: dict[str, str]) -> int:
    from app.core.config import Settings
    from app.providers.storage import FolderStorage, ObjectStorage

    port = env.get("MINIO_PORT", "9000")
    remote = Settings(
        s3_endpoint_url=f"http://localhost:{port}",
        s3_access_key=env.get("MINIO_ROOT_USER", "clipzh"),
        s3_secret_key=env["MINIO_ROOT_PASSWORD"],
    )
    source, target = ObjectStorage(remote), FolderStorage(remote)
    keys: list[str] = []
    for attempt in range(30):
        try:
            keys = await source.list_keys()
            break
        except Exception:
            if attempt == 29:
                raise
            await asyncio.sleep(1)
    for key in keys:
        path = target.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await source.download_file(key, path)
    return len(keys)


def main() -> None:
    if not (ROOT / ".env").exists():
        sys.exit("There is no .env file here, so this folder was never used with Docker.")
    try:
        env = _dotenv()
        print("Starting the Docker database and file store…", flush=True)
        _compose("up", "-d", "postgres", "minio")
        psql = ("exec", "-T", "postgres", "psql", "-U", "clipzh", "-d", "clipzh", "-tAc")
        for _ in range(60):
            try:
                theirs = _version(_compose(*psql, "SELECT version_num FROM alembic_version"))
                break
            except ImportFailedError:
                time.sleep(1)
        else:
            raise ImportFailedError("The Docker database did not start.")
        with database() as uri:
            configure(with_driver(uri))
            migrate()
            if _psql(uri, "-c", "SELECT count(*) FROM users") != "0":
                sys.exit(
                    "The app already has an account outside Docker, so nothing was copied.\n"
                    f"To replace it, move {home()} away and run this again."
                )
            if theirs != _version(_psql(uri, "-c", "SELECT version_num FROM alembic_version")):
                raise ImportFailedError(
                    "The Docker version is older than this one. Run `make up` once, then try again."
                )
            # Files first: the accounts mark the copy as finished.
            files = asyncio.run(_copy_media(env))
            dump = _compose(
                "exec", "-T", "postgres", "pg_dump", "-U", "clipzh", "-d", "clipzh",
                "--data-only", "--schema=public", "--exclude-table=alembic_version",
            )  # fmt: skip
            load_dump(uri, dump)
            count = "SELECT (SELECT count(*) FROM clips), (SELECT count(*) FROM cards)"
            clips, cards = _psql(uri, "-c", count).split("|")
        _compose("down")
    except (ImportFailedError, OSError) as exc:
        sys.exit(f"The copy did not finish, and nothing was changed in Docker.\n{exc}")
    print(f"Copied {clips} clips, {cards} cards and {files} files. Sign in as before.")


if __name__ == "__main__":
    os.umask(0o077)
    main()
