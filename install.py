"""Install CoGravity in one explicitly selected local workspace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

import cogravity
import notify

SOURCE = Path(__file__).resolve().parent
PYTHON = str(Path(sys.executable).resolve())


def load_text(path):
    return path.read_text(encoding="utf-8-sig") if path.exists() else ""


def write(path, text):
    if path.is_symlink():
        raise ValueError(f"拒绝改写链接 {path}")
    if text == load_text(path):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w",
                                     encoding="utf-8", newline="\n") as tmp:
        tmp.write(text)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def fmt(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def turn_hooks(path, disable=False):
    """Merge only our own entries. Never send prompts, commands or tool output to MCP."""
    if path.resolve() != path:
        raise ValueError(f"工作区配置不能是链接 {path}")
    original = load_text(path)
    config = json.loads(original or "{}")
    if disable and "hooks" not in config:
        return original
    hooks = config.setdefault("hooks", {})
    for event in cogravity.TURN_EVENTS:
        entry = {"hooks": [{
            "type": "mcp_tool", "server": "cogravity", "tool": "mail_turn_hook", "timeout": 2,
            "input": {"event": event, "session": "${session_id}", "turn": "${turn_id}"},
        }]}
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"已有不同的 {event} 配置，请先检查 {path}")
        if disable:
            if entry in groups:
                groups.remove(entry)
                if not groups:
                    del hooks[event]
        elif entry not in groups:
            hooks.setdefault(event, []).append(entry)
    if config == json.loads(original or "{}"):
        return original
    return fmt(config)


def configure(root, home, codex, disable=False):
    key = "cogravity-" + hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:12]
    config = home / ".gemini" / "config"
    sidecar = config / "sidecars" / key
    settings = config / "config.json"
    original = load_text(settings)
    user = json.loads(original or "{}")
    user.setdefault("sidecars", {}).setdefault(key, {})["enabled"] = not disable
    turn_file = root / ".codex" / "hooks.json"
    turn_config = turn_hooks(turn_file, disable)

    if not disable:
        codex_file = root / ".codex" / "config.toml"
        mcp_file = root / ".agents" / "mcp_config.json"
        hooks_file = root / ".agents" / "hooks.json"
        for path in (codex_file, mcp_file, hooks_file, root / ".gitignore"):
            if path.resolve() != path:
                raise ValueError(f"工作区配置不能是链接 {path}")

        def launch(mode, role):
            return ["-I", str(SOURCE / "cogravity.py"), mode, role, str(root)]

        toml = load_text(codex_file)
        server = {"command": PYTHON, "args": launch("serve", "codex")}
        current = tomllib.loads(toml).get("mcp_servers", {}).get("cogravity")
        if current is None:
            toml += ("\n" if toml else "") + "[mcp_servers.cogravity]\n"
            for field, value in server.items():
                toml += f"{field} = {json.dumps(value, ensure_ascii=False)}\n"
            tomllib.loads(toml)
        elif current != server:
            raise ValueError(f"已有不同的 cogravity 配置，请先检查 {codex_file}")

        ag = json.loads(load_text(mcp_file) or "{}")
        hooks = json.loads(load_text(hooks_file) or "{}")
        cmd = [PYTHON, *launch("hook", "antigravity")]
        if os.name == "nt":
            if any(c in arg for arg in cmd for c in '&|<>^%"'):
                raise ValueError("工作区或 Python 路径包含不适合 cmd.exe 钩子的特殊字符")
            command = subprocess.list2cmdline(cmd)
        else:
            command = shlex.join(cmd)
        hook = {"PreInvocation": [{"type": "command", "command": command, "timeout": 5}]}
        ag_server = {"command": PYTHON, "args": launch("serve", "antigravity")}
        for target, value in [(ag.setdefault("mcpServers", {}), ag_server), (hooks, hook)]:
            if target.setdefault("cogravity", value) != value:
                raise ValueError("已有不同的 Antigravity cogravity 配置，请先检查 .agents")

        ignore = root / ".gitignore"
        text = load_text(ignore)
        entries = ["/.cogravity/"] + [
            "/" + path.relative_to(root).as_posix()
            for path in (codex_file, turn_file, mcp_file, hooks_file) if not path.exists()]
        missing = [entry for entry in entries if entry not in text.splitlines()]
        if missing:
            write(ignore, text + ("\n" if text and not text.endswith("\n") else "")
                  + "\n".join(missing) + "\n")
        cogravity.connect(root).close()
        write(codex_file, toml)
        write(mcp_file, fmt(ag))
        write(hooks_file, fmt(hooks))

        # The persistent worker runs a private copy, independent of future repo edits.
        worker = sidecar / "notify.py"
        write(worker, load_text(SOURCE / "notify.py"))
        write(sidecar / "sidecar.json", fmt({
            "display_name": f"CoGravity · {root.name}",
            "description": "Notify the two bound chats of new workspace mail.",
            "command": PYTHON,
            "args": ["-I", str(worker), str(root), codex],
            "env": {"COGRAVITY_WORKER_REVISION": hashlib.sha256(worker.read_bytes()).hexdigest()[:12]},
            "restart_policy": "on-failure",
        }))

    write(turn_file, turn_config)
    if json.loads(original or "{}") != user:
        if original:
            backup = config / f"config.before-{key}.json"
            if not backup.exists():
                shutil.copy2(settings, backup)
        if load_text(settings) != original:
            raise RuntimeError("Antigravity 设置已变更，请重新执行安装命令")
        write(settings, fmt(user))
    return key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--disable", action="store_true", help="仅关闭当前工作区的主动提醒")
    args = parser.parse_args()
    workspace = args.workspace.resolve(strict=True)
    if not workspace.is_dir():
        parser.error("工作区必须是已存在的文件夹")
    try:
        cli = None if args.disable else notify.resolve_codex()
    except (OSError, RuntimeError) as exc:
        parser.error(f"未找到支持 queue 的 Codex CLI：{exc}")
    name = configure(workspace, Path.home(), cli, args.disable)
    print("Disabled" if args.disable else "Enabled", name, workspace)
    if not args.disable:
        print("Review the CoGravity hooks in Codex Settings > Hooks to receive mail during active turns.")
