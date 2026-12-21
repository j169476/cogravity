from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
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
            self.assertEqual(notify.deliver("codex", thread, self.cli), "queued")
            self.assertEqual(run.call_args_list[2].args[0], [str(self.cli), "queue", "--help"])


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
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "check-ignore", "-q", ".cogravity/mail.db"], cwd=self.root, check=True)
        install.configure(self.root, self.home, "codex", disable=True)
        self.assertFalse(json.loads(install.load_text(self.settings))["sidecars"][name]["enabled"])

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
        self.assertEqual(mail.status(self.db, "codex")["bindings"], {"codex": new})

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

    def start_server(self, config):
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
                         "cogravity")
        request("notifications/initialized", notification=True)
        self.assertGreaterEqual(len(request("tools/list")["tools"]), 3)

        def call(name, thread=None, **args):
            result = request("tools/call", {"name": name, "arguments": args, "_meta": {"threadId": thread}})
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])
        return call

    def test_real_stdio_and_hook(self):
        install.configure(self.root, self.home, "codex")
        codex = self.start_server(tomllib.loads(install.load_text(
            self.root / ".codex/config.toml"))["mcp_servers"]["cogravity"])
        ag = self.start_server(json.loads(install.load_text(
            self.root / ".agents/mcp_config.json"))["mcpServers"]["cogravity"])
        self.assertEqual(codex("mail_bind", thread=self.codex)["thread"], self.codex)
        hook = json.loads(install.load_text(
            self.root / ".agents/hooks.json"))["cogravity"]["PreInvocation"][0]["command"]
        output = subprocess.run(hook, cwd=self.root, shell=True, check=True, capture_output=True,
                                input=json.dumps(self.event, ensure_ascii=False).encode())
        self.assertIn("injectSteps", json.loads(output.stdout))
        self.assertEqual(ag("mail_status")["bindings"], {"codex": self.codex, "antigravity": self.ag})
        msg = codex("mail_send", body="已修复\n请复核📝")
        self.assertEqual(ag("mail_inbox")["messages"][0]["body"], "已修复\n请复核📝\n\n" + mail.FOOTER)
        ag("mail_send", body="已复核", reply_to=msg["id"])
        self.assertEqual(codex("mail_inbox")["messages"][0]["reply_to"], msg["id"])
        self.assertTrue(ag("mail_status")["sent"][0]["read_at"])


if __name__ == "__main__":
    unittest.main()
