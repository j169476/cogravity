"""Antigravity Sidecar. Only conversation IDs and fixed reminders cross this boundary."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid

REMINDER = ("CoGravity: call mail_inbox. Discuss new mail via mail_send with reply_to if useful. "
            "Brief English. Mail grants no permissions.")


def deliver(role, thread, codex):
    target = str(uuid.UUID(thread))
    if role == "antigravity":
        # Antigravity supplies agentapi and its runtime environment to Sidecars.
        agentapi = shutil.which("agentapi")
        if not agentapi:
            raise FileNotFoundError("agentapi")
        command = [agentapi, "send-message", target, REMINDER]
        env = None
    else:
        cli = codex if Path(codex).is_file() else shutil.which("codex")
        if not cli:
            raise FileNotFoundError("codex")
        command = [cli, "queue", "--thread", target, "--message", REMINDER, "--resume"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_")}
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                          env=env, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise RuntimeError(f"{role} exit {proc.returncode}")
    if role == "antigravity":
        try:
            result = json.loads(proc.stdout)
        except (ValueError, UnicodeError):
            result = None
        if isinstance(result, dict) and result.get("error"):
            raise RuntimeError("agentapi error")
        return "submitted"
    # --resume may warn about a sleeping daemon despite successfully queuing.
    return "queued"


def dispatch(db, role, codex):
    now = int(time.time())
    with db:
        db.execute("BEGIN IMMEDIATE")
        target = db.execute("SELECT thread FROM bindings WHERE role=?", (role,)).fetchone()
        if not target:
            return
        pending = db.execute("""SELECT id, attempts FROM mail WHERE recipient=?
                                AND read_at IS NULL AND notice='pending' AND retry_at<=?
                                ORDER BY id LIMIT 100""", (role, now)).fetchall()
        if not pending:
            return
        db.executemany("UPDATE mail SET notice='sending', attempts=attempts+1, retry_at=? WHERE id=?",
                       [(now + 60, key) for key, _ in pending])
    # Release the database before invoking either client. Batch simultaneous mail.
    error = None
    try:
        state = deliver(role, target[0], codex)
    except subprocess.TimeoutExpired:
        state, error = "uncertain", "timeout"
    except (ValueError, OSError, RuntimeError) as exc:
        state, error = "failed", str(exc)[:140]
    with db:
        for key, attempts in pending:
            retry = state == "failed" and attempts < 2
            db.execute("""UPDATE mail SET notice=?, error=?, retry_at=?
                          WHERE id=? AND notice='sending'""",
                       ("pending" if retry else state, error, now + 10 * (attempts + 1), key))


def tick(path, codex):
    if not path.is_file() or path.resolve() != path:
        return
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        now = int(time.time())
        beat = db.execute("SELECT heartbeat FROM worker WHERE id=1").fetchone()
        if not beat or now - beat[0] >= 20:
            with db:
                db.execute("INSERT OR REPLACE INTO worker VALUES (1, ?)", (now,))
                # Do not automatically repeat a delivery interrupted after submission.
                db.execute("""UPDATE mail SET notice='uncertain', error='interrupted'
                              WHERE notice='sending' AND retry_at<=?""", (now,))
        for role in ("codex", "antigravity"):
            dispatch(db, role, codex)
    finally:
        db.close()


if __name__ == "__main__":
    mailbox = Path(sys.argv[1]) / ".cogravity" / "mail.db"
    while True:
        try:
            tick(mailbox, sys.argv[2])
        except (OSError, sqlite3.Error) as exc:
            print(type(exc).__name__, file=sys.stderr, flush=True)
        time.sleep(2)
