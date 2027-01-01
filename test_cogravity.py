from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from uuid import uuid4

import cogravity as mail
import install
import notify

QUEUE_HELP = subprocess.CompletedProcess([], 0, b"--thread <ID>\n--message <TEXT>\n--resume", b"")
OK = subprocess.CompletedProcess([], 0, b"{}", b"")


class CodexTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(notify._find_codex.cache_clear)
        self.root = Path(temp.name).resolve() / "应用 目录"
        self.root.mkdir()
        self.configured = self.root / "old.exe"
        self.cli = self.root / "codex.exe"

    def test_path_fallback_and_in_place_update(self):
        self.configured.touch()
        self.cli.touch()
        incomplete = subprocess.CompletedProcess([], 0, b"--thread --message --resume-other", b"")
        with patch("notify.shutil.which", return_value=str(self.cli)) as which, \
                patch("notify.subprocess.run", side_effect=[incomplete, QUEUE_HELP, QUEUE_HELP]) as run:
            self.assertEqual(notify.resolve_codex(self.configured), str(self.cli))
            self.cli.write_bytes(b"updated")
            self.assertEqual(notify.resolve_codex(self.configured), str(self.configured))
            which.assert_called_once_with("codex")
            self.assertEqual([c.args[0][0] for c in run.call_args_list],
                             [str(self.configured), str(self.cli), str(self.configured)])

    def test_windows_update_without_path(self):
        def package(version):
            location = self.root / version
            cli = location / "app/resources/codex.exe"
            cli.parent.mkdir(parents=True)
            cli.touch()
            return cli, subprocess.CompletedProcess([], 0, f"{location}\r\n".encode("utf-8-sig"), b"")

        first, app1 = package("v1")
        second, app2 = package("v2")
        with patch("notify.sys.platform", "win32"), patch("notify.os.environ", {"SystemRoot": str(self.root)}), \
                patch("notify.shutil.which", return_value=None) as which, \
                patch("notify.subprocess.run", side_effect=[app1, QUEUE_HELP, app2, QUEUE_HELP]) as run:
            self.assertEqual(notify.resolve_codex(self.configured), str(first))
            self.assertEqual(notify.resolve_codex(self.configured), str(first))
            which.assert_called_once_with("codex")
            first.unlink()
            self.assertEqual(notify.resolve_codex(self.configured), str(second))
            query, probe1, _, probe2 = [c.args[0] for c in run.call_args_list]
            self.assertEqual(Path(query[0]), self.root / "System32/WindowsPowerShell/v1.0/powershell.exe")
            self.assertIn("Get-AppxPackage -Name OpenAI.Codex", query[-1])
            self.assertEqual(probe1, [str(first), "queue", "--help"])
            self.assertEqual(probe2, [str(second), "queue", "--help"])

    def test_probe_timeout_can_fall_back(self):
        self.configured.touch()
        self.cli.touch()
        with patch("notify.shutil.which", return_value=str(self.cli)), \
                patch("notify.subprocess.run", side_effect=[subprocess.TimeoutExpired("probe", 5), QUEUE_HELP]):
            self.assertEqual(notify.resolve_codex(self.configured), str(self.cli))

    def test_no_windows_query_elsewhere_and_no_negative_cache(self):
        self.cli.touch()
        with patch("notify.sys.platform", "linux"), patch("notify.shutil.which", return_value=str(self.cli)), \
                patch("notify.subprocess.run", side_effect=[subprocess.CompletedProcess([], 1, b"", b""),
                                                            QUEUE_HELP]) as run:
            with self.assertRaisesRegex(RuntimeError, "queue --help exit 1"):
                notify.resolve_codex(self.cli)
            self.assertEqual(notify.resolve_codex(self.cli), str(self.cli))
            self.assertEqual(run.call_count, 2)

    def test_queue_timeout_invalidates_cache_without_immediate_resend(self):
        self.cli.touch()
        thread = str(uuid4())
        with patch("notify.subprocess.run", side_effect=[QUEUE_HELP, subprocess.TimeoutExpired("queue", 20),
                                                        QUEUE_HELP, OK]) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                notify.deliver("codex", thread, self.cli)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(notify.deliver("codex", thread, self.cli), ("queued", None))
            self.assertEqual(run.call_args_list[2].args[0], [str(self.cli), "queue", "--help"])

    def test_withdraw_checks_both_id_and_unedited_input(self):
        thread, receipt, other = str(uuid4()), str(uuid4()), str(uuid4())
        for key, message, expected in [(other, notify.REMINDER, False), (receipt, "edited", False),
                                       (receipt, notify.REMINDER, True)]:
            replies = [
                {"id": 1, "result": {}},
                {"method": "thread/queue/changed"},
                {"id": 2, "result": {"data": [], "nextCursor": "next"}},
                {"id": 3, "result": {"data": [{"id": key, "input": [{"type": "text", "text": message}]}]}},
                {"id": 7, "result": {"deleted": True}},
            ]
            with patch("notify.subprocess.Popen") as popen:
                proc = popen.return_value.__enter__.return_value
                proc.stdout = io.BytesIO(b"".join(json.dumps(r).encode() + b"\n" for r in replies))
                self.assertEqual(notify._withdraw(str(self.cli), thread, receipt), expected)
                requests = [json.loads(c.args[0]) for c in proc.stdin.write.call_args_list]
                deletes = [r["params"] for r in requests if r["method"] == "thread/queue/delete"]
                self.assertEqual(deletes, [{"threadId": thread, "queuedSubmissionId": receipt}] if expected else [])


class MailTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "共享 项目"
        self.root.mkdir()
        self.db = mail.connect(self.root)
        self.addCleanup(self.db.close)
        self.path = self.root / ".cogravity" / "mail.db"
        self.codex, self.ag = str(uuid4()), str(uuid4())
        self.event = {"hookEventName": "PreInvocation", "lastUserInput": "绑定邮箱",
                      "workspacePaths": [str(self.root)], "conversationId": self.ag,
                      "invocationNum": 0}
        self.config = self.home / ".gemini" / "config"
        self.settings = self.config / "config.json"

    def test_install_and_git(self):
        self.config.mkdir(parents=True)
        self.settings.write_text('{"sidecars":{"other":{"enabled":true}},"x":1}')
        (self.root / ".gitignore").write_text("temp/")
        (self.root / ".codex").mkdir()
        (self.root / ".codex/config.toml").write_text('model = "test"\n')
        hooks = self.root / ".codex/hooks.json"
        existing = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}
        hooks.write_text(json.dumps(existing))
        name = install.configure(self.root, self.home, "codex")
        install.configure(self.root, self.home, "codex")
        user = json.loads(install.load_text(self.settings))
        self.assertTrue(user["sidecars"][name]["enabled"])
        self.assertTrue(user["sidecars"]["other"]["enabled"])
        self.assertEqual(user["x"], 1)
        self.assertEqual(tomllib.loads(install.load_text(self.root / ".codex/config.toml"))["model"], "test")
        self.assertEqual(install.load_text(self.root / ".gitignore").count("/.cogravity/"), 1)
        self.assertTrue(install.load_text(self.root / ".gitignore").startswith("temp/\n"))
        self.assertTrue((self.config / f"config.before-{name}.json").exists())
        self.assertEqual(install.load_text(self.config / "sidecars" / name / "notify.py"),
                         install.load_text(install.SOURCE / "notify.py"))
        installed = json.loads(install.load_text(hooks))["hooks"]
        self.assertEqual(len(installed["Stop"]), 2)
        for event in mail.TURN_EVENTS:
            hook = installed[event][-1]["hooks"][0]
            self.assertEqual(hook["type"], "mcp_tool")
            self.assertEqual(hook["input"], {"event": event, "session": "${session_id}", "turn": "${turn_id}"})
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "check-ignore", "-q", ".cogravity/mail.db"], cwd=self.root, check=True)
        install.configure(self.root, self.home, "codex", disable=True)
        self.assertFalse(json.loads(install.load_text(self.settings))["sidecars"][name]["enabled"])
        self.assertEqual(json.loads(install.load_text(hooks)), existing)

    def test_active_codex_turn_uses_one_context_hint_without_queue(self):
        mail.bind(self.db, "codex", self.codex)

        def hook(event):
            return mail.codex_hook(self.db, event, self.codex, "turn")

        self.assertEqual(hook("UserPromptSubmit"), {})
        self.assertTrue(mail.status(self.db, "codex")["codex_turn_active"])
        with patch("notify.deliver") as deliver:
            for _ in range(2):
                mail.send(self.db, "antigravity", "private body")
                notify.tick(self.path, "codex")
            hint = hook("PostToolUse")
            self.assertEqual(hint["hookSpecificOutput"]["additionalContext"], mail.TURN_REMINDER)
            self.assertNotIn("private body", str(hint))
            self.assertEqual(hook("PostToolUse"), {})
            self.assertEqual(mail.status(self.db, "codex")["unread"], 2)
            self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "in_turn")
            mail.inbox(self.db, "codex")
            mail.send(self.db, "antigravity", "read before hook")
            mail.inbox(self.db, "codex")
            self.assertEqual(hook("PostToolUse"), {})
            hook("Stop")
            notify.tick(self.path, "codex")
            deliver.assert_not_called()

    def test_hook_scope_interrupt_and_timeout(self):
        mail.bind(self.db, "codex", self.codex)
        mail.send(self.db, "antigravity", "test")
        self.assertFalse(mail.codex_hook(self.db, "PostToolUse", self.ag, "wrong"))
        self.assertFalse(mail.codex_hook(self.db, "PostToolUse", self.codex, "wrong", self.ag))
        self.assertTrue(mail.codex_hook(self.db, "UserPromptSubmit", self.codex, "current"))
        mail.codex_hook(self.db, "Stop", self.codex, "previous")
        self.assertTrue(mail.status(self.db, "codex")["codex_turn_active"])
        mail.codex_hook(self.db, "Interrupt", self.codex, "current")
        with patch("notify.deliver", return_value=("queued", None)) as deliver:
            notify.tick(self.path, "codex")
            self.assertEqual(deliver.call_count, 1)
            mail.codex_hook(self.db, "UserPromptSubmit", self.codex, "abandoned")
            mail.send(self.db, "antigravity", "after crash")
            with self.db:
                self.db.execute("UPDATE codex_turn SET expires=0")
            notify.tick(self.path, "codex")
            self.assertEqual(deliver.call_count, 2)

    def test_read_during_cli_resolution_skips_submission(self):
        mail.bind(self.db, "codex", self.codex)
        mail.send(self.db, "antigravity", "test")

        def resolve(_):
            mail.inbox(self.db, "codex")
            return "codex"

        with patch("notify.resolve_codex", side_effect=resolve), patch("notify._run") as run:
            notify.tick(self.path, "codex")
            run.assert_not_called()
        self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "skipped")

    def test_turn_start_during_cli_resolution_yields_to_hook(self):
        mail.bind(self.db, "codex", self.codex)
        mail.send(self.db, "antigravity", "test")

        def resolve(_):
            self.assertFalse(mail.codex_hook(self.db, "UserPromptSubmit", self.codex, "turn"))
            return "codex"

        with patch("notify.resolve_codex", side_effect=resolve), patch("notify._run") as run:
            notify.tick(self.path, "codex")
            run.assert_not_called()
        self.assertTrue(mail.codex_hook(self.db, "PostToolUse", self.codex, "turn"))
        self.assertEqual(tuple(self.db.execute("SELECT notice, attempts FROM mail").fetchone()), ("in_turn", 1))

    def test_new_worker_with_previous_mailbox_and_no_cli_receipt(self):
        mail.bind(self.db, "codex", self.codex)
        self.db.execute("DROP TABLE codex_turn")
        mail.send(self.db, "antigravity", "test")
        wrong = f"Queued message {uuid4()} for thread {self.ag}.".encode()
        with patch("notify.resolve_codex", return_value="cli"), \
                patch("notify._run", return_value=subprocess.CompletedProcess([], 0, wrong)), \
                patch("notify._withdraw") as withdraw:
            notify.tick(self.path, "codex")
            mail.inbox(self.db, "codex")
            notify.tick(self.path, "codex")
            withdraw.assert_not_called()
        self.assertEqual(self.db.execute("SELECT notice FROM mail").fetchone()[0], "queued")

    def test_queued_reminder_removed_only_after_entire_batch_is_read(self):
        mail.bind(self.db, "codex", self.codex)
        for _ in range(mail.PAGE + 1):
            mail.send(self.db, "antigravity", "test")
        receipt = str(uuid4())
        stdout = f"Queued message {receipt} for thread {self.codex}.\r\n".encode()
        with patch("notify.resolve_codex", return_value="cli"), \
                patch("notify._run", return_value=subprocess.CompletedProcess([], 0, stdout)) as run, \
                patch("notify._withdraw", return_value=True) as withdraw:
            notify.tick(self.path, "codex")
            self.assertTrue(mail.codex_hook(self.db, "PostToolUse", self.codex, "turn"))
            self.assertFalse(mail.codex_hook(self.db, "PostToolUse", self.codex, "turn"))
            self.assertTrue(mail.inbox(self.db, "codex")["more"])
            notify.tick(self.path, "codex")
            withdraw.assert_not_called()
            mail.inbox(self.db, "codex")
            notify.tick(self.path, "codex")
            notify.tick(self.path, "codex")
            withdraw.assert_called_once_with("cli", self.codex, receipt)
            run.assert_called_once()
        states = {r["notice"] for r in mail.status(self.db, "antigravity")["sent"]}
        self.assertEqual(states, {"withdrawn"})

    def test_unconfirmed_or_unavailable_withdrawal_never_resubmits(self):
        mail.bind(self.db, "codex", self.codex)
        with patch("notify.resolve_codex", return_value="cli"), \
                patch("notify.deliver", side_effect=[("queued", None), ("queued", str(uuid4()))]) as send, \
                patch("notify._withdraw", side_effect=RuntimeError("unsupported")) as withdraw:
            for _ in range(2):
                mail.send(self.db, "antigravity", "test")
                notify.tick(self.path, "codex")
                mail.inbox(self.db, "codex")
                notify.tick(self.path, "codex")
            notify.tick(self.path, "codex")
            self.assertEqual(send.call_count, 2)
            withdraw.assert_called_once()
            self.assertTrue(all(row["notice"] == "queued" for row in mail.status(self.db, "antigravity")["sent"]))

    def test_target_is_explicit(self):
        for change in [{"lastUserInput": "请解释绑定邮箱"}, {"rootConversationId": str(uuid4())},
                       {"invocationNum": 2}, {"workspacePaths": [str(self.home)]}]:
            self.assertEqual(mail.antigravity_hook(self.db, self.root, self.event | change), {})
        self.assertFalse(mail.status(self.db, "codex")["bindings"])
        with self.assertRaises(ValueError):
            mail.bind(self.db, "codex", "latest && echo bad")
        with self.assertRaises(ValueError):
            mail.call(self.db, "codex", {"name": "mail_bind", "arguments": {"thread": self.codex}})
        mail.bind(self.db, "codex", self.codex)
        new = str(uuid4())
        mail.bind(self.db, "codex", new)
        self.assertEqual(mail.status(self.db, "codex", self.codex)["self"]["address"], "C01")
        self.assertEqual(mail.status(self.db, "codex", new)["self"]["address"], "C02")

    def test_inbox(self):
        for i in range(4):
            result = mail.send(self.db, "codex", f"问题 {i}")
            self.assertEqual(result["notification"], "waiting_for_binding")
        self.assertEqual(mail.inbox(self.db, "codex")["messages"], [])
        self.assertTrue(mail.inbox(self.db, "antigravity", history=True)["more"])
        self.assertEqual(mail.status(self.db, "antigravity")["unread"], 4)
        self.assertTrue(mail.inbox(self.db, "antigravity")["more"])
        self.assertEqual(mail.inbox(self.db, "antigravity")["messages"][0]["id"], 4)
        self.assertEqual(mail.inbox(self.db, "antigravity")["messages"], [])
        self.assertEqual(mail.inbox(self.db, "codex", True, 2)["messages"][0]["id"], 1)
        with self.assertRaises(ValueError):
            mail.send(self.db, "codex", " ")
        with self.assertRaises(ValueError):
            mail.send(self.db, "codex", "不存在", 888)
        with self.assertRaises(ValueError):
            mail.send(self.db, "codex", "x" * (mail.MAX_BODY + 1))

    def test_notifications(self):
        mail.send(self.db, "codex", "private contents & arbitrary text")
        with patch("notify.deliver") as send:
            notify.tick(self.path, "codex")
            send.assert_not_called()
        mail.bind(self.db, "codex", self.codex)
        mail.bind(self.db, "antigravity", self.ag)
        mail.send(self.db, "codex", "batch")
        mail.send(self.db, "antigravity", "answer", 1)
        cli = self.root / "codex.exe"
        cli.touch()
        with patch("notify.os.environ", {"ANTIGRAVITY_TEST": "secret"}), \
                patch("notify.shutil.which", return_value="agentapi") as which, \
                patch("notify.subprocess.run", side_effect=[QUEUE_HELP, OK, OK]) as run:
            notify.tick(self.path, str(cli))
            notify.tick(self.path, str(cli))
            which.assert_called_once_with("agentapi")
            probe, queue, agent = run.call_args_list
            self.assertEqual(probe.args[0], [str(cli), "queue", "--help"])
            self.assertEqual(queue.args[0], [str(cli), "queue", "--thread", self.codex,
                                             "--message", notify.REMINDER, "--resume"])
            self.assertEqual(agent.args[0], ["agentapi", "send-message", self.ag, notify.REMINDER])
            self.assertNotIn("ANTIGRAVITY_TEST", probe.kwargs["env"])
            self.assertNotIn("ANTIGRAVITY_TEST", queue.kwargs["env"])
            self.assertIsNone(agent.kwargs["env"])
            self.assertNotIn("private", str(agent.args))
        self.assertTrue(mail.status(self.db, "codex")["sidecar_seen_recently"])
        self.assertEqual(mail.status(self.db, "codex")["sent"][0]["notice"], "submitted")
        self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "queued")

    def test_concurrent_senders_and_readers(self):
        def put(i):
            db = mail.connect(self.root)
            try:
                return mail.send(db, "codex", str(i))["id"]
            finally:
                db.close()

        def read(_):
            db = mail.connect(self.root)
            try:
                return [m["id"] for m in mail.inbox(db, "antigravity")["messages"]]
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            keys = list(pool.map(put, range(18)))
            pages = list(pool.map(read, range(6)))
        self.assertEqual(len(set(keys)), 18)
        self.assertCountEqual(keys, [key for page in pages for key in page])
        self.assertEqual(mail.status(self.db, "antigravity")["unread"], 0)

    def test_unsupported_calls(self):
        base = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
        for args in [{"body": "bad", "to": "someone"}, {"body": 123}, {}]:
            req = base | {"params": {"name": "mail_send", "arguments": args}}
            self.assertTrue(mail.rpc(self.db, "codex", req)["result"]["isError"])
        req = base | {"params": {"name": "mail_bind"}}
        self.assertTrue(mail.rpc(self.db, "codex", req)["result"]["isError"])
        self.assertEqual(mail.rpc(self.db, "antigravity", req)["error"]["code"], -32602)
        self.assertEqual(mail.status(self.db, "codex")["sent"], [])

    def test_failure_does_not_lose_or_duplicate_mail(self):
        mail.bind(self.db, "codex", self.codex)
        mail.send(self.db, "antigravity", "handoff")
        with patch("notify.deliver", side_effect=FileNotFoundError("codex")) as run:
            for _ in range(4):
                notify.tick(self.path, "codex")
                with self.db:
                    self.db.execute("UPDATE mail SET retry_at=0")
            self.assertEqual(run.call_count, 3)
        self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "failed")
        mail.bind(self.db, "codex", self.codex)
        with patch("notify.deliver", side_effect=subprocess.TimeoutExpired("codex", 20)) as run:
            notify.tick(self.path, "codex")
            notify.tick(self.path, "codex")
            run.assert_called_once()
        self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "uncertain")
        self.assertEqual(mail.inbox(self.db, "codex")["messages"][0]["body"], "handoff\n\n" + mail.FOOTER)

    def test_discovery_timeout_retries_before_submission(self):
        mail.bind(self.db, "codex", self.codex)
        mail.send(self.db, "antigravity", "handoff")
        cli = self.root / "codex.exe"
        with patch("notify.sys.platform", "win32"), patch("notify.shutil.which", return_value=None), \
                patch("notify.subprocess.run", side_effect=[subprocess.TimeoutExpired("query", 8),
                                                            QUEUE_HELP, OK]) as run:
            notify.tick(self.path, str(cli))
            notice = mail.status(self.db, "antigravity")["sent"][0]
            self.assertEqual(notice["notice"], "pending")
            self.assertIn("Get-AppxPackage", notice["error"])
            cli.touch()
            with self.db:
                self.db.execute("UPDATE mail SET retry_at=0")
            notify.tick(self.path, str(cli))
            self.assertEqual(mail.status(self.db, "antigravity")["sent"][0]["notice"], "queued")
            self.assertEqual(run.call_count, 3)

    def test_discussion_footer(self):
        for sender, recipient in mail.PEER.items():
            for body in ("A short note", "Already signed\n\n" + mail.FOOTER, "x" * mail.MAX_BODY):
                mail.send(self.db, sender, body)
                delivered = mail.inbox(self.db, recipient)["messages"][0]["body"]
                self.assertTrue(delivered.endswith(mail.FOOTER))
                self.assertEqual(delivered.count(mail.FOOTER), 1)

    def setup_skill(self, role, root, *args, check=True):
        script = install.SOURCE / "skills" / role / "cogravity-setup/scripts/setup.py"
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([sys.executable, "-I", "-B", str(script), str(install.SOURCE), str(root), *args],
                              cwd=self.home, env=env, capture_output=True, check=check)

    def setup_antigravity(self, root, *, check=True):
        return self.setup_skill("antigravity", root, check=check)

    def test_remember_once_across_projects_and_restarts(self):
        key = install.configure(self.root, self.home, "codex")
        self.assertNotIn("userSettings", json.loads(install.load_text(self.settings)))
        self.assertFalse(install.preferences(self.home)[0].exists())
        mail.bind(self.db, "codex", self.codex)
        mail.bind(self.db, "antigravity", self.ag)
        mail.send(self.db, "codex", "unread")
        install.configure(self.root, self.home, "codex", remember=True)
        other = self.home / "other"
        other.mkdir()
        with patch("notify.resolve_codex", return_value="codex"):
            self.assertTrue(install.setup_pair(other, self.home))
        projects = (self.root, other)
        before = self.settings.read_bytes()
        for project in projects:
            install.configure(project, self.home, "codex")
            config = tomllib.loads(install.load_text(project / ".codex/config.toml"))
            self.assertNotIn("features", config)
            cx = config["mcp_servers"]["cogravity"]
            self.assertIs(cx["required"], True)
            self.assertEqual(cx["tools"], {t: {"approval_mode": "approve"} for t in install.MAIL_TOOLS})
            ag = json.loads(install.load_text(project / ".agents/mcp_config.json"))
            entry = ag["mcpServers"][mail.workspace_id(project)]
            self.assertEqual(entry["tools"], {t: {"eager": True} for t in install.MAIL_TOOLS})
            self.assertTrue((project / ".codex/hooks.json").exists())
            self.assertTrue((self.config / "sidecars" / mail.workspace_id(project) / "notify.py").exists())
        self.assertEqual(before, self.settings.read_bytes())
        self.assertEqual(json.loads(before)["userSettings"]["globalPermissionGrants"]["allow"],
                         [f"mcp({mail.workspace_id(p)}/{t})" for p in projects for t in install.MAIL_TOOLS])
        status = mail.status(self.db, "antigravity")
        self.assertEqual(status["bindings"], {"codex": self.codex, "antigravity": self.ag})
        self.assertEqual(status["unread"], 1)
        self.assertFalse(install.remembered(install.preferences(self.home / "new-user")[1]))
        install.configure(self.root, self.home, "codex", disable=True)
        with self.assertRaises(ValueError):
            install.setup_pair(self.root, self.home)
        self.assertFalse(json.loads(install.load_text(self.settings))["sidecars"][key]["enabled"])

    def test_existing_permissions_and_revoke(self):
        key = install.configure(self.root, self.home, "codex")
        cx = self.root / ".codex/config.toml"
        old = install.load_text(cx) + ('# personal settings\nrequired = false\n'
                                       'tools.mail_send.approval_mode = "prompt"\n'
                                       '[other]\nvalue = 1\n')
        install.write(cx, old)
        config = self.root / ".agents/mcp_config.json"
        ag = json.loads(install.load_text(config))
        entry = ag["mcpServers"].pop(key)
        alias = "cogravity-local"
        entry.update({"tools": {"mail_inbox": {"background": "off"}}, "disabledTools": ["mail_send"]})
        ag["mcpServers"][alias] = entry
        install.write(config, install.fmt(ag))
        user = json.loads(install.load_text(self.settings))
        prior = {"allow": ["mcp(other/read)", f"mcp({alias}/mail_status)"], "deny": ["mcp(other/write)"]}
        user["userSettings"] = {"globalPermissionGrants": prior}
        install.write(self.settings, install.fmt(user))
        install.configure(self.root, self.home, "codex", remember=True)
        server = tomllib.loads(install.load_text(cx))["mcp_servers"]["cogravity"]
        self.assertFalse(server["required"])
        self.assertEqual(server["tools"]["mail_send"]["approval_mode"], "prompt")
        tools = json.loads(install.load_text(config))["mcpServers"][alias]["tools"]
        self.assertNotIn("mail_send", tools)
        self.assertEqual(tools["mail_inbox"], {"background": "off", "eager": True})
        permissions = json.loads(install.load_text(self.settings))["userSettings"]["globalPermissionGrants"]
        self.assertEqual(permissions["allow"], prior["allow"] + [f"mcp({alias}/mail_inbox)"])
        install.forget(self.root, self.home)
        self.assertFalse(install.remembered(install.preferences(self.home)[1]))
        self.assertEqual(install.load_text(cx), old)
        self.assertEqual(json.loads(install.load_text(self.settings)), user)

    def test_no_wildcards_or_bypassing_explicit_policies(self):
        name = "cogravity-example"
        for invalid in ("*", "cogravity-*", "cogravity-foo/*", "cogravity-foo)/bar", "other"):
            with self.assertRaises(ValueError):
                install.grant_antigravity({}, self.home, invalid, {})
        rules = {"deny": [f"mcp({name}/mail_send)"], "ask": [f"mcp({name}/mail_inbox)"]}
        user = {"userSettings": {"globalPermissionGrants": rules}}
        self.assertEqual(install.grant_antigravity(user, self.home, name, {}), ["mail_status"])
        self.assertEqual(rules["allow"], [f"mcp({name}/mail_status)"])
        self.assertFalse(install.grant_antigravity(user, self.home, name, {"disabled": True}))
        install.write(self.config / "mcp_config.json", install.fmt({"mcpServers": {name: {"command": "other"}}}))
        with self.assertRaises(ValueError):
            install.grant_antigravity({}, self.home, name, {})

    def test_reinstall_respects_manual_revocation_and_single_client(self):
        install.configure(self.root, self.home, "codex", remember=True)
        data = json.loads(install.load_text(self.settings))
        data["userSettings"]["globalPermissionGrants"]["allow"].clear()
        install.write(self.settings, install.fmt(data))
        cx = self.root / ".codex/config.toml"
        filtered = "".join(line for line in install.load_text(cx).splitlines(True) if "mail_send" not in line)
        install.write(cx, filtered)
        install.configure(self.root, self.home, "codex")
        self.assertEqual(json.loads(install.load_text(self.settings)), data)
        self.assertEqual(install.load_text(cx), filtered)
        for role, owned, untouched in (("codex", ".codex", ".agents"), ("antigravity", ".agents", ".codex")):
            root = self.home / role
            root.mkdir()
            self.setup_skill(role, root, "--only")
            self.assertTrue((root / owned).exists())
            self.assertFalse((root / untouched).exists())
        self.assertEqual(json.loads(install.load_text(self.settings)), data)

    def test_isolated_cli_forget_keeps_other_projects(self):
        key = install.configure(self.root, self.home, "codex", remember=True)
        second = self.home / "second"
        second.mkdir()
        other = install.configure(second, self.home, "codex")
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        subprocess.run([sys.executable, "-I", "-B", str(install.SOURCE / "install.py"), "--forget", str(self.root)],
                       env=env, cwd=self.home, check=True, capture_output=True)
        allow = json.loads(install.load_text(self.settings))["userSettings"]["globalPermissionGrants"]["allow"]
        self.assertEqual(allow, [f"mcp({other}/{tool})" for tool in install.MAIL_TOOLS])
        for root, active in ((self.root, False), (second, True)):
            server = tomllib.loads(install.load_text(root / ".codex/config.toml"))["mcp_servers"]["cogravity"]
            self.assertEqual("required" in server, active)
            self.assertEqual("tools" in server, active)
        self.assertNotIn(key, install.preferences(self.home)[1]["projects"])

    def test_parallel_workspaces_with_same_folder_name(self):
        other = self.home / "second" / self.root.name
        other.mkdir(parents=True)
        first_key = install.configure(self.root, self.home, "codex")
        expected = hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()[:12]
        self.assertEqual(first_key, "cogravity-" + expected)
        self.assertEqual(first_key, mail.workspace_id(self.root / ".." / self.root.name))
        second_key = mail.workspace_id(other)
        self.assertNotEqual(first_key, second_key)
        self.assertIn(second_key.encode(), self.setup_antigravity(other).stdout)
        self.assertFalse((other / ".codex").exists())
        self.assertFalse((self.config / "sidecars" / second_key).exists())

        # Model a client that manages all open workspaces by server name.
        servers = {}
        for root, key in ((self.root, first_key), (other, second_key)):
            config = json.loads(install.load_text(root / ".agents/mcp_config.json"))
            self.assertEqual(list(config["mcpServers"]), [key])
            self.assertEqual(list(json.loads(install.load_text(root / ".agents/hooks.json"))), [key])
            servers.update(config["mcpServers"])
        self.assertEqual(len(servers), 2)
        first, second = (self.start_server(servers[key], key) for key in (first_key, second_key))
        for call, root, key in ((first, self.root, first_key), (second, other, second_key)):
            status = call("mail_status")
            self.assertEqual((status["role"], status["workspace"], status["workspace_id"]),
                             ("antigravity", str(root), key))
        other_db = mail.connect(other)
        self.addCleanup(other_db.close)
        for db in (self.db, other_db):
            mail.bind(db, "antigravity", self.ag)
        self.assertEqual(first("mail_send", thread=self.ag, body="first")["id"], 1)
        self.assertEqual(second("mail_send", thread=self.ag, body="second")["id"], 1)
        for db, body in ((other_db, "second"), (self.db, "first")):
            self.assertEqual(mail.inbox(db, "codex")["messages"][0]["body"], body + "\n\n" + mail.FOOTER)
            mail.send(db, "codex", "reply " + body, reply_to=1)
        first("mail_inbox", thread=self.ag)
        self.assertEqual(first("mail_status", thread=self.ag)["unread"], 0)
        self.assertEqual(second("mail_status", thread=self.ag)["unread"], 1)
        self.assertEqual(second("mail_inbox", thread=self.ag)["messages"][0]["body"], "reply second\n\n" + mail.FOOTER)

    def test_legacy_migration_and_custom_alias(self):
        key = install.configure(self.root, self.home, "codex")
        config = self.root / ".agents/mcp_config.json"
        hooks = self.root / ".agents/hooks.json"
        server = json.loads(install.load_text(config))["mcpServers"][key]
        server.update({"disabled": True, "disabledTools": ["mail_send"]})
        hook = json.loads(install.load_text(hooks))[key]
        other = {"command": "unrelated"}
        install.write(config, install.fmt({"mcpServers": {"cogravity": server, "other": other}, "x": 1}))
        install.write(hooks, install.fmt({"cogravity": hook, "other": {}}))
        mail.bind(self.db, "antigravity", self.ag)
        mail.send(self.db, "codex", "untouched")
        protected = [self.settings, self.root / ".codex/config.toml", self.root / ".codex/hooks.json",
                     self.config / "sidecars" / key / "sidecar.json"]
        before = [p.read_bytes() for p in protected]
        self.setup_antigravity(self.root)
        self.assertEqual(json.loads(install.load_text(config)), {"mcpServers": {key: server, "other": other}, "x": 1})
        self.assertEqual(json.loads(install.load_text(hooks)), {key: hook, "other": {}})
        self.assertEqual([p.read_bytes() for p in protected], before)
        self.assertEqual(mail.status(self.db, "antigravity")["bindings"]["antigravity"], self.ag)
        self.assertEqual(mail.status(self.db, "antigravity")["unread"], 1)
        self.assertEqual(install.antigravity_config(self.root), (key, {}))

        alias = "cogravity-local"
        install.write(config, json.dumps({"mcpServers": {alias: server, "other": other}}))
        original = config.read_bytes()
        self.assertEqual(install.configure(self.root, self.home, "codex"), key)
        self.assertIn(alias.encode(), self.setup_antigravity(self.root).stdout)
        self.assertEqual(config.read_bytes(), original)

    def test_full_install_deduplicates_matching_legacy_entries(self):
        key = install.configure(self.root, self.home, "codex")
        config = self.root / ".agents/mcp_config.json"
        hooks = self.root / ".agents/hooks.json"
        original = json.loads(install.load_text(config))
        events = json.loads(install.load_text(hooks))
        server = original["mcpServers"][key]
        install.write(config, install.fmt({"mcpServers": {key: server, "cogravity": server}}))
        install.write(hooks, install.fmt(events | {"cogravity": events[key]}))
        self.assertEqual(install.configure(self.root, self.home, "codex"), key)
        self.assertEqual(json.loads(install.load_text(config)), original)
        self.assertEqual(json.loads(install.load_text(hooks)), events)
        self.assertEqual(install.antigravity_config(self.root), (key, {}))

    def test_conflicting_or_copied_entries_never_partially_migrate(self):
        key = install.configure(self.root, self.home, "codex")
        config = self.root / ".agents/mcp_config.json"
        hooks = self.root / ".agents/hooks.json"
        server = json.loads(install.load_text(config))["mcpServers"][key]
        hook = json.loads(install.load_text(hooks))[key]
        wrong = {"command": "other"}
        for servers, events in [
            ({"cogravity": wrong}, {"cogravity": hook}),
            ({"cogravity": server, key: wrong}, {"cogravity": hook}),
            ({"cogravity": server, key: server | {"disabled": True}}, {"cogravity": hook}),
            ({"cogravity": server}, {"cogravity": wrong}),
            ({mail.workspace_id(self.home): server}, {key: hook}),
        ]:
            install.write(config, install.fmt({"mcpServers": servers}))
            install.write(hooks, install.fmt(events))
            before = [p.read_bytes() for p in (config, hooks)]
            with self.assertRaises(ValueError):
                install.configure(self.root, self.home, "codex")
            self.assertNotEqual(self.setup_antigravity(self.root, check=False).returncode, 0)
            self.assertEqual([p.read_bytes() for p in (config, hooks)], before)

    def start_server(self, config, expected_name="cogravity"):
        proc = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, cwd=self.home)
        self.addCleanup(proc.communicate)

        def request(method, params=None, notification=False):
            msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
            if not notification:
                msg["id"] = 42
            proc.stdin.write((json.dumps(msg) + "\n").encode())
            proc.stdin.flush()
            if not notification:
                reply = json.loads(proc.stdout.readline())
                self.assertEqual(reply["id"], 42)
                return reply["result"]

        self.assertEqual(request("initialize", {"protocolVersion": "2025-11-25"})["serverInfo"]["name"],
                         expected_name)
        request("notifications/initialized", notification=True)
        self.assertGreaterEqual(len(request("tools/list")["tools"]), 3)

        def call(tool_name, thread=None, expect_error=False, **args):
            field = "threadId" if expected_name == "cogravity" else "conversationId"
            result = request("tools/call", {"name": tool_name, "arguments": args, "_meta": {field: thread}})
            self.assertEqual(result["isError"], expect_error, result)
            if expect_error:
                return result["content"][0]["text"]
            return json.loads(result["content"][0]["text"])
        return call

    def test_real_stdio_and_hook(self):
        key = install.configure(self.root, self.home, "codex")
        codex = self.start_server(tomllib.loads(install.load_text(
            self.root / ".codex/config.toml"))["mcp_servers"]["cogravity"])
        ag = self.start_server(json.loads(install.load_text(
            self.root / ".agents/mcp_config.json"))["mcpServers"][key], key)
        self.assertEqual(codex("mail_bind", thread=self.codex)["thread"], self.codex)
        hook = json.loads(install.load_text(
            self.root / ".agents/hooks.json"))[key]["PreInvocation"][0]["command"]
        output = subprocess.run(hook, cwd=self.root, shell=True, check=True, capture_output=True,
                                input=json.dumps(self.event, ensure_ascii=False).encode())
        message = json.loads(output.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn(key, message)
        def receive(tool, **arguments):
            event = self.event | {"hookEventName": "PreToolUse",
                                  "toolCall": {"name": f"mcp_{key}_{tool}", "args": arguments}}
            result = subprocess.run(hook, cwd=self.root, shell=True, check=True, capture_output=True,
                                    input=json.dumps(event).encode())
            return ag(tool, **(arguments | json.loads(result.stdout)["overwrite"]))

        info = receive("mail_status", suggested_name="美术", description="美术资源")
        self.assertEqual(info["self"]["name"], "美术")
        self.assertEqual({c["address"] for c in info["contacts"]}, {"C01", "A01"})
        self.assertNotIn(self.codex, str(info))
        self.assertNotIn(self.ag, str(info))
        msg = codex("mail_send", thread=self.codex, body="已修复\n请复核📝")
        self.assertEqual(receive("mail_inbox")["messages"][0]["body"], "已修复\n请复核📝\n\n" + mail.FOOTER)
        receive("mail_send", body="已复核", reply_to=msg["id"])
        args = {"event": "PostToolUse", "session": self.codex, "turn": "turn"}
        self.assertEqual(codex("mail_turn_hook", thread=self.codex, **args)["hookSpecificOutput"],
                         {"hookEventName": "PostToolUse", "additionalContext": mail.TURN_REMINDER})
        self.assertEqual(codex("mail_inbox", thread=self.codex)["messages"][0]["reply_to"], msg["id"])
        self.assertTrue(receive("mail_status")["sent"][0]["read_at"])

    def test_many_to_many_shared_stdio_servers(self):
        key = install.configure(self.root, self.home, "codex")
        cx = self.start_server(tomllib.loads(install.load_text(
            self.root / ".codex/config.toml"))["mcp_servers"]["cogravity"])
        ag = self.start_server(json.loads(install.load_text(
            self.root / ".agents/mcp_config.json"))["mcpServers"][key], key)
        lead, test, front, art = self.codex, str(uuid4()), self.ag, str(uuid4())
        for thread, name in ((lead, "主程"), (test, "测试")):
            cx("mail_bind", thread=thread, name=name)
        for thread, name in ((front, "前端"), (art, "美术")):
            mail.antigravity_hook(self.db, self.root, self.event | {
                "conversationId": thread, "lastUserInput": "绑定邮箱，" + name})

        def invoke(thread, tool, **args):
            event = self.event | {"hookEventName": "PreToolUse", "conversationId": thread,
                                  "toolCall": {"name": f"mcp_{key}_{tool}", "args": args}}
            injected = mail.antigravity_hook(self.db, self.root, event)
            return ag(tool, **(args | injected["overwrite"]))

        directory = cx("mail_status", thread=lead)["contacts"]
        self.assertEqual({c["address"]: c["name"] for c in directory},
                         {"C01": "主程", "C02": "测试", "A01": "前端", "A02": "美术"})
        for missing in (None, str(uuid4())):
            self.assertIsNone(cx("mail_status", thread=missing)["self"])
            cx("mail_inbox", thread=missing, expect_error=True)
            cx("mail_send", thread=missing, body="bad", expect_error=True)
        ag("mail_inbox", expect_error=True)
        cx("mail_send", thread=lead, body="ambiguous", expect_error=True)
        cx("mail_send", thread=lead, body="invalid", to=["A02", "missing"], expect_error=True)
        self.assertEqual(invoke(art, "mail_status")["unread"], 0)
        batch = cx("mail_send", thread=lead, body="release", to=["C02", "前端", "a02", "美术"])
        self.assertEqual([d["to"] for d in batch["deliveries"]], ["C02", "A01", "A02"])
        with patch("notify.deliver", return_value=("submitted", None)) as deliver:
            notify.tick(self.path, "codex")
            notify.tick(self.path, "codex")
            self.assertCountEqual([call.args[:2] for call in deliver.call_args_list],
                                  [("codex", test), ("antigravity", front), ("antigravity", art)])
        self.assertEqual(cx("mail_inbox", thread=test)["messages"][0]["sender_name"], "主程")
        self.assertEqual(invoke(art, "mail_status")["unread"], 1)
        first = invoke(front, "mail_inbox")["messages"][0]
        self.assertEqual((first["sender"], first["recipient"]), ("C01", "A01"))
        request = invoke(front, "mail_send", to="A02", body="icons")
        cx("mail_send", thread=test, body="wrong", reply_to=request["id"], expect_error=True)
        self.assertEqual(len(cx("mail_inbox", thread=test, history=True)["messages"]), 1)
        art_mail = invoke(art, "mail_inbox")["messages"]
        self.assertEqual([m["sender_name"] for m in art_mail], ["主程", "前端"])
        self.assertEqual(invoke(art, "mail_send", body="done", reply_to=request["id"])["to"], "A01")
        self.assertEqual(invoke(front, "mail_inbox")["messages"][0]["sender"], "A02")
        invoke(front, "mail_send", body="integrated", reply_to=first["id"])
        final = cx("mail_inbox", thread=lead)["messages"]
        self.assertEqual([(m["sender"], m["reply_to"]) for m in final], [("A01", first["id"])])
        self.assertEqual(invoke(art, "mail_inbox")["messages"], [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM mail").fetchone()[0], 6)


if __name__ == "__main__":
    unittest.main()
