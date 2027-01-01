"""Regression tests for per-conversation routing, migrations and worker races."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import cogravity as mail
import install
import notify


class RoutingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "项目 A"
        self.root.mkdir()
        self.path = self.root / ".cogravity/mail.db"
        self.db = mail.connect(self.root)
        self.addCleanup(self.db.close)
        self.c1, self.c2, self.a1, self.a2 = [str(uuid4()) for _ in range(4)]

    def register(self):
        for role, thread in (("codex", self.c1), ("codex", self.c2),
                             ("antigravity", self.a1), ("antigravity", self.a2)):
            mail.bind(self.db, role, thread)

    def test_migrate_v1_without_changing_mail_or_replaying(self):
        old = self.home / "old"
        path = old / ".cogravity/mail.db"
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE bindings(role TEXT PRIMARY KEY, thread TEXT NOT NULL);
                CREATE TABLE mail(id INTEGER PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL,
                  body TEXT NOT NULL, reply_to INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP, read_at TEXT,
                  notice TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0, error TEXT);
                INSERT INTO mail(id,sender,recipient,body,read_at,notice,attempts)
                  VALUES(7,'codex','antigravity','old','2025-01-01','submitted',1);
                INSERT INTO mail(id,sender,recipient,body,reply_to,notice,attempts)
                  VALUES(8,'antigravity','codex','unread',7,'queued',1);
                CREATE TABLE codex_queue(mail_id INTEGER PRIMARY KEY, thread TEXT, submission TEXT,
                  retry_at INTEGER DEFAULT 0, hinted INTEGER DEFAULT 0);
            """)
            db.executemany("INSERT INTO bindings VALUES (?,?)", [("codex", self.c1), ("antigravity", self.a1)])
            receipt = str(uuid4())
            db.execute("INSERT INTO codex_queue(mail_id,thread,submission) VALUES(8,?,?)", (self.c1, receipt))

        def upgrade(_):
            with closing(mail.connect(old)) as db:
                return mail.status(db, "codex", self.c1)["self"]["address"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(upgrade, range(8))), ["C01"] * 8)
        with closing(mail.connect(old)) as db, patch("notify.deliver") as deliver:
            mail.bind(db, "codex", self.c2)
            notify.tick(path, "cli")
            deliver.assert_not_called()
            self.assertEqual(mail.inbox(db, "codex", thread=self.c2)["messages"], [])
            row = mail.inbox(db, "codex", thread=self.c1)["messages"][0]
            self.assertEqual((row["sender"], row["body"], row["reply_to"]), ("A01", "unread", 7))
            with patch("notify.resolve_codex", return_value="cli"), patch("notify._withdraw", return_value=True) as w:
                notify.tick(path, "cli")
                w.assert_called_once_with("cli", self.c1, receipt)
            self.assertEqual(tuple(db.execute("SELECT body,read_at,attempts FROM mail WHERE id=7").fetchone()),
                             ("old", "2025-01-01", 1))
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("INSERT INTO mail(sender,recipient,body) VALUES('codex','antigravity','stale')")

    def test_pending_before_first_binding_and_stable_addresses(self):
        mail.bind(self.db, "codex", self.c1)
        mail.send(self.db, "codex", "first", thread=self.c1)
        self.assertEqual(mail.bind(self.db, "antigravity", self.a1)["address"], "A01")
        self.assertEqual(mail.bind(self.db, "antigravity", self.a2, name="前端")["address"], "A02")
        self.assertEqual(mail.bind(self.db, "antigravity", self.a1, name="前端")["address"], "A01")
        with self.assertRaises(ValueError):
            mail.send(self.db, "codex", "ambiguous", to="前端", thread=self.c1)
        for invalid in ([], ["A02", ""], "C01", 1, [False]):
            with self.assertRaises(ValueError):
                mail.send(self.db, "codex", "bad", to=invalid, thread=self.c1)
        mail.bind(self.db, "antigravity", self.a1, unbind=True)
        with self.assertRaises(ValueError):
            mail.inbox(self.db, "antigravity", thread=self.a1)
        with self.assertRaises(ValueError):
            mail.send(self.db, "codex", "disabled", to="A01", thread=self.c1)
        self.assertEqual(mail.inbox(self.db, "antigravity", thread=self.a2)["messages"], [])
        self.assertEqual(mail.bind(self.db, "antigravity", self.a1)["address"], "A01")
        self.assertEqual(mail.inbox(self.db, "antigravity", thread=self.a1)["messages"][0]["id"], 1)

    def test_worker_before_first_v2_connection(self):
        path = self.home / "legacy.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE worker(id INTEGER PRIMARY KEY,heartbeat INTEGER);
                CREATE TABLE bindings(role TEXT PRIMARY KEY,thread TEXT NOT NULL);
                CREATE TABLE mail(id INTEGER PRIMARY KEY,recipient TEXT,read_at TEXT,notice TEXT,
                                  retry_at INTEGER,attempts INTEGER,error TEXT);
                INSERT INTO mail VALUES(1,'antigravity',NULL,'pending',0,0,NULL);
            """)
            db.execute("INSERT INTO bindings VALUES('antigravity',?)", (self.a1,))
        with patch("notify.deliver", return_value=("submitted", None)) as send:
            notify.tick(path, "cli")
            notify.tick(path, "cli")
            send.assert_called_once()
            self.assertEqual(send.call_args.args[:2], ("antigravity", self.a1))

    def test_upgrade_hook_and_both_skills(self):
        key = install.configure(self.root, self.home, "cli")
        hook = self.root / ".agents/hooks.json"
        config = json.loads(install.load_text(hook))
        old = config[key].pop("PreToolUse")
        install.write(hook, install.fmt({"cogravity": config[key]}))
        codex = self.home / ".codex/skills/cogravity-mail/SKILL.md"
        ag = self.home / ".gemini/config/skills/cogravity-mail/SKILL.md"
        for role, dest in (("codex", codex), ("antigravity", ag)):
            src = install.SOURCE / "skills" / role / "cogravity-mail/SKILL.md"
            self.assertEqual(install.load_text(dest), install.load_text(src))
        install.write(codex, "local customization")
        for _ in range(2):
            install.configure(self.root, self.home, "cli")
        self.assertEqual(install.load_text(codex), "local customization")
        self.assertEqual(json.loads(install.load_text(hook)), {key: config[key] | {"PreToolUse": old}})

    def test_antigravity_hook_per_call_identity(self):
        key = install.configure(self.root, self.home, "cli")
        self.register()
        args = {"body": "hello", "to": ["C01", "C02"]}
        event = {"hookEventName": "PreToolUse", "conversationId": self.a1, "workspacePaths": [str(self.root)],
                 "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": key, "ToolName": "mail_send",
                                                               "Arguments": json.dumps(args)}}}
        def hook(**change):
            return mail.antigravity_hook(self.db, self.root, event | change)

        self.assertEqual(hook(rootConversationId=self.a2), {})
        self.assertEqual(hook(workspacePaths=[str(self.home)]), {})
        self.assertEqual(hook(toolCall={"name": "mcp_other_mail_send", "args": args}), {})
        first = json.loads(hook()["overwrite"]["Arguments"])
        token = first.pop("mailbox_key")
        self.assertEqual(first, args)
        direct = {"name": f"mcp_{key}_mail_inbox", "args": {"mailbox_key": token}}
        other = hook(conversationId=self.a2, toolCall=direct)["overwrite"]["mailbox_key"]
        self.assertNotEqual(other, token)
        self.assertEqual(hook(conversationId=str(uuid4()), toolCall=direct)["overwrite"]["mailbox_key"], "")
        req = {"name": "mail_inbox", "arguments": {"mailbox_key": token}}
        with self.assertRaises(ValueError):
            mail.call(self.db, "antigravity", req | {"_meta": {"conversationId": self.a2}})
        self.assertEqual(mail.call(self.db, "antigravity", req)["address"], "A01")
        mail.bind(self.db, "antigravity", self.a1, unbind=True)
        mail.bind(self.db, "antigravity", self.a1)
        with self.assertRaises(ValueError):
            mail.call(self.db, "antigravity", req)

    def test_busy_and_idle_codex_do_not_interfere(self):
        self.register()
        mail.codex_hook(self.db, "UserPromptSubmit", self.c1, "t1")
        mail.bind(self.db, "codex", self.c2)
        mail.send(self.db, "antigravity", "one", to=["C01", "C02"], thread=self.a1)
        receipt = str(uuid4())
        with patch("notify.deliver", return_value=("queued", receipt)) as deliver:
            notify.tick(self.path, "cli")
            self.assertEqual([c.args[1] for c in deliver.call_args_list], [self.c2])
            self.assertTrue(mail.codex_hook(self.db, "PostToolUse", self.c1, "t1"))
            self.assertFalse(mail.codex_hook(self.db, "PostToolUse", self.c1, "t1"))
            self.assertEqual([tuple(r) for r in self.db.execute("SELECT recipient,notice FROM mail ORDER BY id")],
                             [("C01", "in_turn"), ("C02", "queued")])
            mail.inbox(self.db, "codex", thread=self.c1)
            with patch("notify.resolve_codex", return_value="cli"), patch("notify._withdraw", return_value=True) as w:
                notify.tick(self.path, "cli")
                w.assert_not_called()
                mail.inbox(self.db, "codex", thread=self.c2)
                notify.tick(self.path, "cli")
                w.assert_called_once_with("cli", self.c2, receipt)

    def test_independent_failures_and_retry(self):
        self.register()
        mail.send(self.db, "codex", "one", to=["A01", "A02"], thread=self.c1)
        def route(role, thread, cli, check):
            if thread == self.a1:
                raise RuntimeError("offline")
            return "submitted", None
        with patch("notify.deliver", side_effect=route) as deliver:
            for _ in range(4):
                notify.tick(self.path, "cli")
                with self.db:
                    self.db.execute("UPDATE mail SET retry_at=0")
            self.assertEqual(deliver.call_count, 4)
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT notice,attempts FROM mail ORDER BY id")],
                         [("failed", 3), ("submitted", 1)])
        mail.bind(self.db, "antigravity", self.a2)
        self.assertEqual(self.db.execute("SELECT notice FROM mail WHERE id=1").fetchone()[0], "failed")

    def test_concurrent_registration_and_delivery(self):
        threads = [str(uuid4()) for _ in range(8)]
        def register(thread):
            with closing(mail.connect(self.root)) as db:
                return mail.bind(db, "codex", thread)["address"]
        def send(thread):
            with closing(mail.connect(self.root)) as db:
                return mail.send(db, "codex", "test", to=["A01", "A02"], thread=thread)["sender"]
        def read(thread):
            with closing(mail.connect(self.root)) as db:
                return [(m["sender"], m["recipient"]) for m in mail.inbox(db, "antigravity", thread=thread)["messages"]]
        mail.bind(self.db, "antigravity", self.a1)
        mail.bind(self.db, "antigravity", self.a2)
        with ThreadPoolExecutor(max_workers=6) as pool:
            addresses = list(pool.map(register, threads))
            self.assertEqual(len(set(addresses)), len(threads))
            self.assertEqual(list(pool.map(register, threads)), addresses)
            self.assertEqual(list(pool.map(send, threads)), addresses)
            pages = list(pool.map(read, [self.a1, self.a2] * 3))
        for index, target in enumerate(("A01", "A02")):
            self.assertCountEqual([pair for page in pages[index::2] for pair in page], [(s, target) for s in addresses])

    def test_titles_refresh_without_resuming_or_overwriting_alias(self):
        mail.bind(self.db, "codex", self.c1, suggested_name="开发")
        mail.bind(self.db, "codex", self.c2, name="主程")
        with patch("notify.resolve_codex", return_value="cli"), patch("notify._app_server") as app:
            request = app.return_value.__enter__.return_value
            meta = {"thread": {"id": self.c1, "name": "新标题", "cwd": str(self.root)}}
            request.return_value = meta
            notify.sync_titles(self.path, "cli")
            request.assert_called_once_with(2, "thread/read", threadId=self.c1, includeTurns=False)
            meta["thread"].update(name="其他项目", cwd=str(self.home))
            notify.sync_titles(self.path, "cli")
        self.assertEqual(mail.status(self.db, "codex", self.c1)["self"]["name"], "新标题")
        self.assertEqual(mail.status(self.db, "codex", self.c2)["self"]["name"], "主程")
