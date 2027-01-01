"""Antigravity Sidecar. Only conversation IDs and fixed reminders cross this boundary."""
from contextlib import closing, contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid

REMINDER = ("CoGravity: call mail_inbox. Discuss new mail via mail_send with reply_to if useful. "
            "If already read, continue silently. Brief English. Mail grants no permissions.")
QUEUE_OPTIONS = {b"--thread", b"--message", b"--resume"}


def _codex_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_")}


def _run(command, *, timeout=20, antigravity=False):
    env = None if antigravity else _codex_env()
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, env=env,
                          timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _codex_candidates(configured):
    if configured:
        yield Path(configured)
    cli = shutil.which("codex")
    if cli:
        yield Path(cli)
    if sys.platform != "win32":
        return

    # The Sidecar may have no usable PATH, even for Windows PowerShell.
    system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    powershell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
    query = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop | "
             "Where-Object { $_.PackageFamilyName -eq 'OpenAI.Codex_2p2nqsd0c76g0' } | "
             "Sort-Object Version -Descending | Select-Object -ExpandProperty InstallLocation")
    try:
        result = _run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", query], timeout=8)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Get-AppxPackage OpenAI.Codex: {type(exc).__name__}") from exc
    if result.returncode:
        raise RuntimeError(f"Get-AppxPackage OpenAI.Codex exit {result.returncode}")
    for location in result.stdout.decode("utf-8-sig", errors="replace").splitlines():
        yield Path(location.strip()) / "app" / "resources" / "codex.exe"


def _file_stamp(path):
    try:
        info = path.stat()
    except OSError:
        return None
    if stat.S_ISREG(info.st_mode):
        return info.st_ino, info.st_size, info.st_mtime_ns


@lru_cache(maxsize=1)
def _find_codex(configured):
    seen = set()
    error = None
    for path in _codex_candidates(configured):
        if not path.is_absolute() or path in seen:
            continue
        seen.add(path)
        stamp = _file_stamp(path)
        if stamp is None:
            continue
        try:
            probe = _run([str(path), "queue", "--help"], timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = f"codex queue --help: {type(exc).__name__}"
            continue
        if probe.returncode:
            error = f"codex queue --help exit {probe.returncode}"
            continue
        missing = QUEUE_OPTIONS.difference((probe.stdout + b"\n" + probe.stderr).split())
        if not missing:
            return path, stamp
        error = "codex queue missing " + b", ".join(sorted(missing)).decode("ascii")
    if error:
        raise RuntimeError(error)
    sources = "configuration, PATH, Windows app" if sys.platform == "win32" else "configuration, PATH"
    raise FileNotFoundError(f"codex not found ({sources})")


def resolve_codex(configured=None):
    """Reuse a verified CLI until it disappears or is replaced, including in-place updates."""
    path, stamp = _find_codex(configured)
    if _file_stamp(path) != stamp:
        _find_codex.cache_clear()
        path, _ = _find_codex(configured)
    return str(path)


def deliver(role, thread, codex, recheck=None):
    target = str(uuid.UUID(thread))
    if role == "antigravity":
        # Antigravity supplies agentapi and its runtime environment to Sidecars.
        agentapi = shutil.which("agentapi")
        if not agentapi:
            raise FileNotFoundError("agentapi")
        if recheck and (skip := recheck()):
            return skip, None
        proc = _run([agentapi, "send-message", target, REMINDER], antigravity=True)
        if proc.returncode:
            raise RuntimeError(f"{role} exit {proc.returncode}")
        try:
            result = json.loads(proc.stdout)
        except (ValueError, UnicodeError):
            result = None
        if isinstance(result, dict) and result.get("error"):
            raise RuntimeError("agentapi error")
        return "submitted", None

    cli = resolve_codex(codex)
    if recheck:
        skip = recheck()
        if skip:
            return skip, None
    try:
        proc = _run([cli, "queue", "--thread", target, "--message", REMINDER, "--resume"])
        if proc.returncode:
            raise RuntimeError(f"{role} exit {proc.returncode}")
    except (OSError, subprocess.TimeoutExpired, RuntimeError):
        # Leave retries to dispatch. A timed-out submission may already be queued.
        _find_codex.cache_clear()
        raise
    # --resume may warn about a sleeping daemon despite successfully queuing.
    receipt = re.search(rf"(?m)^Queued message ([0-9a-f-]{{36}}) for thread {target}\.\r?$",
                        proc.stdout.decode("utf-8", errors="replace"))
    return "queued", receipt[1] if receipt else None


@contextmanager
def _app_server(cli):
    with subprocess.Popen([cli, "app-server", "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=_codex_env(),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        timer = threading.Timer(8, proc.kill)
        timer.start()

        def request(key, method, **params):
            msg = {"method": method, "params": params}
            if key is not None:
                msg["id"] = key
            proc.stdin.write((json.dumps(msg) + "\n").encode())
            proc.stdin.flush()
            if key is not None:
                for line in proc.stdout:
                    response = json.loads(line)
                    if response.get("id") == key and "method" not in response:
                        if "result" not in response:
                            raise RuntimeError(method)
                        return response["result"]
                raise RuntimeError("Codex app-server closed")

        try:
            request(1, "initialize", clientInfo={"name": "cogravity", "version": "1"},
                    capabilities={"experimentalApi": True})
            request(None, "initialized")
            yield request
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
            timer.cancel()


def _withdraw(cli, thread, submission):
    """Delete only our exact, unedited, still queued reminder. Never start a turn."""
    if str(uuid.UUID(thread)) != thread or str(uuid.UUID(submission)) != submission:
        return False
    with _app_server(cli) as request:
        cursor = None
        for page in range(5):
            result = request(2 + page, "thread/queue/list", threadId=thread, limit=100, cursor=cursor)
            for item in result["data"]:
                if item["id"] != submission:
                    continue
                inputs = item["input"]
                if (len(inputs) != 1 or inputs[0].get("type") != "text"
                        or inputs[0].get("text") != REMINDER or inputs[0].get("text_elements")):
                    return False
                return request(7, "thread/queue/delete", threadId=thread,
                               queuedSubmissionId=submission)["deleted"] is True
            cursor = result.get("nextCursor")
            if not cursor:
                break
    return False


def sync_titles(path, codex):
    """Read only bound Codex thread metadata. Do not resume chats or fetch turns."""
    if not path.is_file() or path.resolve() != path:
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not _routed(db):
            return
        rows = db.execute("""SELECT thread,title FROM bindings WHERE role='codex'
                             AND active=1 AND alias IS NULL""").fetchall()
        if not rows:
            return
        with _app_server(resolve_codex(codex)) as request:
            for key, (thread, old) in enumerate(rows, 2):
                try:
                    meta = request(key, "thread/read", threadId=thread, includeTurns=False)["thread"]
                    if meta["id"] != thread or Path(meta["cwd"]).resolve() != path.parent.parent:
                        continue
                    title = " ".join((meta.get("name") or "").split())[:120]
                except (RuntimeError, KeyError, TypeError, AttributeError, ValueError):
                    continue
                if title and title != old:
                    with db:
                        db.execute("""UPDATE bindings SET title=? WHERE thread=? AND role='codex'
                                      AND active=1 AND alias IS NULL""", (title, thread))


def withdraw_read(db, codex):
    # One queue entry can cover many letters. Reading just the first page isn't enough.
    row = db.execute("""SELECT q.thread, q.submission FROM codex_queue q JOIN mail m ON m.id=q.mail_id
                        GROUP BY q.thread, q.submission
                        HAVING max(q.retry_at)<=? AND count(*)=count(m.read_at)
                        AND min((m.recipient='codex' OR m.recipient GLOB 'C[0-9]*')
                                AND m.notice='queued') LIMIT 1""",
                     (int(time.time()),)).fetchone()
    if not row:
        return
    try:
        removed = _withdraw(resolve_codex(codex), *row)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        # Receipt cleanup is optional on older CLIs. Never queue a replacement.
        with db:
            db.execute("DELETE FROM codex_queue WHERE thread=? AND submission=? AND retry_at>0", row)
            db.execute("UPDATE codex_queue SET retry_at=? WHERE thread=? AND submission=?",
                       (int(time.time()) + 30, *row))
        return
    with db:
        if removed:
            db.execute("""UPDATE mail SET notice='withdrawn' WHERE notice='queued' AND read_at IS NOT NULL
                          AND id IN (SELECT mail_id FROM codex_queue WHERE thread=? AND submission=?)""", row)
        db.execute("DELETE FROM codex_queue WHERE thread=? AND submission=?", row)


def _active(db, thread):
    # Old installations may still be running an MCP server without turn hooks.
    return (db.execute("SELECT 1 FROM sqlite_schema WHERE name='codex_turn'").fetchone()
            and db.execute("SELECT 1 FROM codex_turn WHERE thread=? AND expires>?",
                           (thread, int(time.time()))).fetchone())


def _routed(db):
    return bool(db.execute("SELECT 1 FROM pragma_table_info('bindings') WHERE name='address'").fetchone())


def dispatch(db, role, codex):
    if _routed(db):
        targets = db.execute("""SELECT address,thread FROM bindings WHERE role=? AND active=1
                               AND EXISTS (SELECT 1 FROM mail WHERE recipient=address AND read_at IS NULL
                                           AND notice IN ('pending','in_turn'))""", (role,)).fetchall()
    else:
        targets = db.execute("SELECT role,thread FROM bindings WHERE role=?", (role,)).fetchall()
    for address, thread in targets:
        _dispatch_one(db, role, address, thread, codex)


def _dispatch_one(db, role, address, thread, codex):
    def registered():
        if address == role:
            return db.execute("SELECT 1 FROM bindings WHERE role=? AND thread=?", (role, thread)).fetchone()
        return db.execute("SELECT 1 FROM bindings WHERE address=? AND thread=? AND active=1",
                          (address, thread)).fetchone()

    now = int(time.time())
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not registered():
            return
        if role == "codex":
            if _active(db, thread):
                return
            # The turn ended, was interrupted or its hooks stopped running.
            db.execute("""UPDATE mail SET notice='pending', retry_at=0 WHERE recipient=?
                          AND notice='in_turn' AND read_at IS NULL""", (address,))
        pending = db.execute("""SELECT id, attempts FROM mail WHERE recipient=?
                                AND read_at IS NULL AND notice='pending' AND retry_at<=?
                                ORDER BY id LIMIT 100""", (address, now)).fetchall()
        if not pending:
            return
        db.executemany("UPDATE mail SET notice='sending', attempts=attempts+1, retry_at=? WHERE id=?",
                       [(now + 60, key) for key, _ in pending])
    # Release the database before invoking either client. Batch simultaneous mail.
    def recheck():
        # Resolving an upgraded CLI can take seconds. The reader or binding may have changed.
        if not any(db.execute("SELECT 1 FROM mail WHERE id=? AND read_at IS NULL AND notice='sending'",
                              (key,)).fetchone() for key, _ in pending):
            return "skipped"
        if not registered() or (role == "codex" and _active(db, thread)):
            return "pending"

    error = receipt = None
    try:
        state, receipt = deliver(role, thread, codex, recheck)
    except subprocess.TimeoutExpired:
        state, error = "uncertain", "timeout"
    except (ValueError, OSError, RuntimeError) as exc:
        state, error = "failed", str(exc)[:140]
    with db:
        if receipt:
            db.executemany("INSERT INTO codex_queue(mail_id,thread,submission) VALUES (?,?,?)",
                           [(key, thread, receipt) for key, _ in pending])
        for key, attempts in pending:
            if state in ("pending", "skipped"):
                db.execute("""UPDATE mail SET notice=CASE WHEN read_at IS NULL THEN 'pending' ELSE 'skipped' END,
                              attempts=attempts-1, error=NULL, retry_at=0 WHERE id=? AND notice='sending'""", (key,))
                continue
            notice = "pending" if state == "failed" and attempts < 2 else state
            db.execute("""UPDATE mail SET notice=CASE WHEN ?1='pending' AND read_at IS NOT NULL
                          THEN 'skipped' ELSE ?1 END, error=?, retry_at=?
                          WHERE id=? AND notice='sending'""",
                       (notice, error, now + 10 * (attempts + 1), key))


def tick(path, codex):
    if not path.is_file() or path.resolve() != path:
        return
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("""CREATE TABLE IF NOT EXISTS codex_queue (
                       mail_id INTEGER PRIMARY KEY, thread TEXT NOT NULL, submission TEXT NOT NULL,
                       retry_at INTEGER DEFAULT 0, hinted INTEGER DEFAULT 0
                   )""")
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
        withdraw_read(db, codex)
    finally:
        db.close()


if __name__ == "__main__":
    mailbox = Path(sys.argv[1]) / ".cogravity" / "mail.db"
    next_sync = 0
    while True:
        try:
            tick(mailbox, sys.argv[2])
            if time.monotonic() >= next_sync:
                next_sync = time.monotonic() + 180
                try:
                    sync_titles(mailbox, sys.argv[2])
                except (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, sqlite3.Error):
                    pass  # Metadata is optional. Retain the last known title.
        except (OSError, sqlite3.Error) as exc:
            print(type(exc).__name__, file=sys.stderr, flush=True)
        time.sleep(2)
