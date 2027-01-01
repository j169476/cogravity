"""Install CoGravity in one explicitly selected local workspace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

SOURCE = Path(__file__).resolve().parent
if __name__ == "__main__" and sys.flags.safe_path:
    sys.path.insert(0, str(SOURCE))

import cogravity
import notify

PYTHON = str(Path(sys.executable).resolve())
MAIL_TOOLS = ("mail_status", "mail_inbox", "mail_send")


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


def preferences(home):
    """Only a local opt-in for this checkout and this exact set of tools counts."""
    path = home / ".cogravity" / "automation.json"
    if path.resolve() != path:
        raise ValueError(f"拒绝使用链接配置 {path}")
    data = json.loads(load_text(path) or "{}")
    if not isinstance(data, dict):
        raise ValueError(f"无效的 CoGravity 设置 {path}")
    return path, data


def remembered(data):
    return (data.get("enabled") is True and data.get("checkout") == str(SOURCE)
            and data.get("tools") == list(MAIL_TOOLS))


def enabled_tools(server, codex=False):
    if server.get("enabled") is False or server.get("disabled"):
        return []
    allow = server.get("enabled_tools" if codex else "enabledTools")
    deny = server.get("disabled_tools" if codex else "disabledTools", [])
    if not isinstance(deny, list) or (allow is not None and not isinstance(allow, list)):
        raise ValueError("CoGravity 工具列表格式错误")
    return [tool for tool in MAIL_TOOLS if tool not in deny
            and (allow is None or (not codex and not allow) or tool in allow)]


def codex_config(root, automatic=False, grant=False):
    """Preserve the user's TOML and validate the result against the intended changes."""
    path = root / ".codex" / "config.toml"
    if path.resolve() != path:
        raise ValueError(f"工作区配置不能是链接 {path}")
    text = load_text(path)
    data = tomllib.loads(text)
    servers = data.setdefault("mcp_servers", {})
    server = {"command": PYTHON, "args": ["-I", str(SOURCE / "cogravity.py"), "serve", "codex", str(root)]}
    current = servers.get("cogravity")
    if current is None:
        text += ("\n" if text else "") + "[mcp_servers.cogravity]\n"
        for field, value in server.items():
            text += f"{field} = {json.dumps(value, ensure_ascii=False)}\n"
        current = servers["cogravity"] = server
    elif (not isinstance(current, dict) or "url" in current
          or any(current.get(k) != v for k, v in server.items())):
        raise ValueError(f"已有不同的 cogravity 配置，请先检查 {path}")

    lines = []
    if automatic and current.get("enabled", True):
        # Require just this local server. A cached catalog alone does not open stdio.
        if "required" not in current and current.get("startup_readiness", "connection") == "connection":
            current["required"] = True
            lines.append("required = true")
        if grant and current.get("default_tools_approval_mode", "auto") == "auto":
            for tool in enabled_tools(current, codex=True):
                tools = current.setdefault("tools", {})
                if tool not in tools:
                    tools[tool] = {"approval_mode": "approve"}
                    lines.append(f'tools.{tool}.approval_mode = "approve"')
    if lines:
        header = re.compile(r'(?m)^[ \t]*\[mcp_servers\.cogravity\][ \t]*(?:#[^\n]*)?\n')
        block = "".join(line + "  # CoGravity automatic\n" for line in lines)
        text = header.sub(lambda m: m[0] + block, text, count=1)
    if tomllib.loads(text) != data:
        raise ValueError(f"无法安全合并 CoGravity 配置，请检查 {path}")
    return text


def _project_entry(entries, key, expected, path):
    """Migrate only the matching launcher, preserving local options and explicit aliases."""
    if not isinstance(entries, dict):
        raise ValueError(f"无效的 Antigravity 配置 {path}")
    aliases = []
    for name, entry in entries.items():
        # A copied project can still point at the original project's mailbox.
        if name != key and re.fullmatch(r"cogravity-[0-9a-f]{12}", name):
            raise ValueError(f"发现其他工作区的 {name}，请先检查 {path}")
        matches = isinstance(entry, dict) and all(entry.get(k) == v for k, v in expected.items())
        if matches and name != "cogravity":
            aliases.append(name)
        if not matches and name in ("cogravity", key):
            raise ValueError(f"已有不同的 {name} 配置，请先检查 {path}")
    if len(aliases) > 1:
        raise ValueError(f"同一工作区有多个 CoGravity 配置，请先检查 {path}")
    name = aliases[0] if aliases else key
    if "cogravity" in entries:
        if name in entries and entries[name] != entries["cogravity"]:
            raise ValueError(f"新旧 CoGravity 配置不一致，请先检查 {path}")
        entries[name] = entries.pop("cogravity")
    else:
        entries.setdefault(name, expected)
    return name


def antigravity_config(root, automatic=False):
    """Validate both project files before either installer writes any changes."""
    root = root.resolve(strict=True)
    config = root / ".agents" / "mcp_config.json"
    hooks = root / ".agents" / "hooks.json"
    for path in (config, hooks):
        if path.resolve() != path:
            raise ValueError(f"工作区配置不能是链接 {path}")

    script = str(SOURCE / "cogravity.py")
    server = {"command": PYTHON, "args": ["-I", script, "serve", "antigravity", str(root)]}
    cmd = [PYTHON, "-I", script, "hook", "antigravity", str(root)]
    if os.name == "nt" and any(c in arg for arg in cmd for c in '&|<>^%"'):
        raise ValueError("工作区或 Python 路径包含不适合 cmd.exe 钩子的特殊字符")
    command = subprocess.list2cmdline(cmd) if os.name == "nt" else shlex.join(cmd)
    hook = {"PreInvocation": [{"type": "command", "command": command, "timeout": 5}]}

    originals = {path: load_text(path) or "{}" for path in (config, hooks)}
    ag, events = (json.loads(originals[path]) for path in (config, hooks))
    if not isinstance(ag, dict):
        raise ValueError(f"无效的 Antigravity 配置 {config}")
    key = cogravity.workspace_id(root)
    name = _project_entry(ag.setdefault("mcpServers", {}), key, server, config)
    hook_name = _project_entry(events, key, hook, hooks)
    # Use the same launcher so a v1 binding hook can be upgraded without replacing it.
    group = {"matcher": "^(call_mcp_tool|mcp_.*_mail_(status|inbox|send))$",
             "hooks": hook["PreInvocation"]}
    groups = events[hook_name].setdefault("PreToolUse", [])
    if not isinstance(groups, list):
        raise ValueError(f"无效的 PreToolUse 配置 {hooks}")
    if group not in groups:
        groups.append(group)
    if automatic:
        entry = ag["mcpServers"][name]
        for tool in enabled_tools(entry):
            entry.setdefault("tools", {}).setdefault(tool, {}).setdefault("eager", True)
    changes = {path: fmt(data) for path, data in ((config, ag), (hooks, events))
               if data != json.loads(originals[path])}
    return name, changes


def grant_antigravity(user, home, name, entry):
    # Antigravity stores these rules by server name in user settings, not by folder.
    if not re.fullmatch(r"cogravity-[A-Za-z0-9_.-]+", name):
        raise ValueError(f"请在 Antigravity 手动授权自定义服务 {name}，不能自动授权此名称")
    global_config = home / ".gemini" / "config" / "mcp_config.json"
    if name in json.loads(load_text(global_config) or "{}").get("mcpServers", {}):
        raise ValueError(f"同名全局 MCP 服务 {name}，未授权")
    rules = user.setdefault("userSettings", {}).setdefault("globalPermissionGrants", {})
    allow = rules.setdefault("allow", [])
    if any(not isinstance(rules.get(key, []), list) for key in ("allow", "ask", "deny")):
        raise ValueError("Antigravity 权限设置格式错误")
    added = []
    for tool in enabled_tools(entry):
        rule = f"mcp({name}/{tool})"
        matches = ("mcp(*)", f"mcp({name}/*)", rule)
        if any(r in rules.get(group, []) for group in ("ask", "deny", "allow") for r in matches):
            continue
        allow.append(rule)
        added.append(tool)
    return added


def install_worker(sidecar, root, codex):
    # The persistent worker runs a private copy, independent of future repo edits.
    worker = sidecar / "notify.py"
    manifest = sidecar / "sidecar.json"
    if any(f.resolve() != f for f in (worker, manifest)):
        raise ValueError(f"拒绝改写链接配置 {sidecar}")
    current = json.loads(load_text(manifest) or "{}")
    args = current.get("args", [])
    if len(args) == 4 and Path(args[-1]) == Path(codex):
        # Avoid restarting the worker when Windows only changed the casing of .EXE.
        codex = args[-1]
    write(worker, load_text(SOURCE / "notify.py"))
    updated = {
        "display_name": f"CoGravity · {root.name}",
        "description": "Notify registered chats of new workspace mail.",
        "command": PYTHON,
        "args": ["-I", str(worker), str(root), codex],
        "env": {"COGRAVITY_WORKER_REVISION": hashlib.sha256(worker.read_bytes()).hexdigest()[:12]},
        "restart_policy": "on-failure",
    }
    if current != updated:
        write(manifest, fmt(updated))


def install_mail_skill(home, role):
    base = home / (".codex" if role == "codex" else ".gemini/config")
    target = base / "skills/cogravity-mail/SKILL.md"
    source = SOURCE / "skills" / role / "cogravity-mail/SKILL.md"
    if target.resolve() != target or target.exists() or not source.is_file():
        return  # Keep locally customized instructions.
    write(target, load_text(source))


def forget(root, home):
    """Stop enrolling new projects and undo only this project's own approval entries."""
    path, prefs = preferences(home)
    if not prefs:
        return
    if prefs.get("checkout") != str(SOURCE):
        raise ValueError(f"设置属于其他 CoGravity 安装目录，请先检查 {path}")
    record = prefs.get("projects", {}).pop(cogravity.workspace_id(root), None)
    if record:
        config = root / ".codex" / "config.toml"
        settings = home / ".gemini" / "config" / "config.json"
        if any(f.resolve() != f for f in (config, settings)):
            raise ValueError("拒绝改写链接配置")
        old = codex_config(root)
        updated = re.sub(r'(?m)^(?:required = true|tools\.mail_(?:status|inbox|send)\.approval_mode = "approve")'
                         r'  # CoGravity automatic\n', "", old)
        expected = tomllib.loads(old)
        server = expected["mcp_servers"]["cogravity"]
        if "required = true  # CoGravity automatic\n" in old:
            server.pop("required", None)
        for tool in MAIL_TOOLS:
            if f'tools.{tool}.approval_mode = "approve"  # CoGravity automatic\n' in old:
                opts = server["tools"][tool]
                opts.pop("approval_mode", None)
                if not opts:
                    del server["tools"][tool]
                if not server["tools"]:
                    del server["tools"]
        if tomllib.loads(updated) != expected:
            raise ValueError(f"无法安全撤销 CoGravity 配置，请检查 {config}")
        original = load_text(settings)
        user = json.loads(original or "{}")
        allow = user.get("userSettings", {}).get("globalPermissionGrants", {}).get("allow", [])
        for tool in record["added"]:
            rule = f'mcp({record["name"]}/{tool})'
            if tool in MAIL_TOOLS and rule in allow:
                allow.remove(rule)
        if old != updated:
            write(config, updated)
        if user != json.loads(original or "{}"):
            if load_text(settings) != original:
                raise RuntimeError("Antigravity 设置已变更，请重试")
            write(settings, fmt(user))
    prefs["enabled"] = False
    write(path, fmt(prefs))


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


def configure(root, home, codex, disable=False, *, remember=False):
    root = root.resolve(strict=True)
    key = cogravity.workspace_id(root)
    config = home / ".gemini" / "config"
    sidecar = config / "sidecars" / key
    settings = config / "config.json"
    if settings.resolve() != settings:
        raise ValueError(f"拒绝改写链接配置 {settings}")
    original = load_text(settings)
    user = json.loads(original or "{}")
    user.setdefault("sidecars", {}).setdefault(key, {})["enabled"] = not disable
    turn_file = root / ".codex" / "hooks.json"
    turn_config = turn_hooks(turn_file, disable)
    automatic = False

    if not disable:
        pref_file, prefs = preferences(home)
        if remember:
            if prefs and prefs.get("checkout") != str(SOURCE):
                raise ValueError(f"已有其他安装目录的授权，请检查 {pref_file}")
            prefs.update(enabled=True, checkout=str(SOURCE), tools=list(MAIL_TOOLS))
        automatic = remembered(prefs)
        codex_file = root / ".codex" / "config.toml"
        name, ag_changes = antigravity_config(root, automatic)
        # A reinstall must not silently restore a grant the user removed.
        projects = prefs.setdefault("projects", {})
        toml = codex_config(root, automatic, grant=key not in projects)
        if automatic and key in projects and projects[key]["name"] != name:
            raise ValueError("MCP 名称已变更，请先用 --forget 撤销原名称的授权，再用 --remember 启用")
        if automatic and key not in projects:
            if any(v["name"] == name for v in projects.values()):
                raise ValueError(f"其他工作区已使用 {name}，未授权")
            mcp_file = root / ".agents" / "mcp_config.json"
            ag = json.loads(ag_changes.get(mcp_file) or load_text(mcp_file))
            added = grant_antigravity(user, home, name, ag["mcpServers"][name])
            projects[key] = {"name": name, "added": added}

        ignore = root / ".gitignore"
        if ignore.resolve() != ignore:
            raise ValueError(f"工作区配置不能是链接 {ignore}")
        text = load_text(ignore)
        entries = ["/.cogravity/"] + [
            "/" + path.relative_to(root).as_posix()
            for path in (codex_file, turn_file, *ag_changes) if not path.exists()]
        missing = [entry for entry in entries if entry not in text.splitlines()]
        if missing:
            write(ignore, text + ("\n" if text and not text.endswith("\n") else "")
                  + "\n".join(missing) + "\n")
        cogravity.connect(root).close()
        write(codex_file, toml)
        for path, content in ag_changes.items():
            write(path, content)

        install_worker(sidecar, root, codex)
        for role in cogravity.PEER:
            install_mail_skill(home, role)

    write(turn_file, turn_config)
    if json.loads(original or "{}") != user:
        if original:
            backup = config / f"config.before-{key}.json"
            if not backup.exists():
                shutil.copy2(settings, backup)
        if load_text(settings) != original:
            raise RuntimeError("Antigravity 设置已变更，请重新执行安装命令")
        write(settings, fmt(user))
    if automatic:
        write(pref_file, fmt(prefs))
    return key


def setup_pair(root, home, *, remember=False):
    """Both setup skills share the opt-in. Never revive an explicitly paused Sidecar."""
    if not remember and not remembered(preferences(home)[1]):
        return False
    settings = json.loads(load_text(home / ".gemini/config/config.json") or "{}")
    if settings.get("sidecars", {}).get(cogravity.workspace_id(root), {}).get("enabled") is False:
        raise ValueError("该项目已暂停提醒。可用 --only 仅配置当前端，或运行 install.py 恢复提醒。")
    key = configure(root, home, notify.resolve_codex(), remember=remember)
    name, _ = antigravity_config(root)
    print(f"CoGravity {key} ready in {root}, Antigravity MCP {name}.")
    print("Review new Codex hooks once in Settings > Hooks. Existing bindings are preserved.")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, nargs="?", default=Path.cwd())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--disable", action="store_true", help="仅关闭当前工作区的主动提醒")
    mode.add_argument("--remember", action="store_true",
                      help="为此安装目录记住双端自动配置，允许本项目和今后安装的项目查状态、收信及发信")
    mode.add_argument("--forget", action="store_true",
                      help="停止为新项目自动配置，并撤销安装器为当前项目添加的自动授权")
    args = parser.parse_args()
    workspace = args.workspace.resolve(strict=True)
    if not workspace.is_dir():
        parser.error("工作区必须是已存在的文件夹")
    try:
        if args.forget:
            forget(workspace, Path.home())
            print("Automatic setup off. Removed installer-added approvals for", workspace)
            sys.exit(0)
        cli = None if args.disable else notify.resolve_codex()
        name = configure(workspace, Path.home(), cli, args.disable, remember=args.remember)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print("Disabled" if args.disable else "Enabled", name, workspace)
    if not args.disable:
        if remembered(preferences(Path.home())[1]):
            print("Automatic setup enabled for this checkout: mail_status, mail_inbox, mail_send.")
        print("Review the CoGravity hooks in Codex Settings > Hooks to receive mail during active turns.")
