"""Configure only the current project's Antigravity mailbox and binding hook."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    source = args.checkout.resolve(strict=True)
    root = args.project.resolve(strict=True)
    if not root.is_dir() or not all((source / f).is_file() for f in ("install.py", "cogravity.py")):
        parser.error("Expected a CoGravity checkout and an existing project directory")

    sys.path.insert(0, str(source))
    import cogravity
    from install import PYTHON, fmt, load_text, write

    config = root / ".agents" / "mcp_config.json"
    hooks = root / ".agents" / "hooks.json"
    ignore = root / ".gitignore"
    for path in (config, hooks, ignore):
        if path.resolve() != path:
            parser.error(f"Refusing linked file: {path}")

    script = str(source / "cogravity.py")
    server = {"command": PYTHON, "args": ["-I", script, "serve", "antigravity", str(root)]}
    cmd = [PYTHON, "-I", script, "hook", "antigravity", str(root)]
    if os.name == "nt" and any(c in arg for arg in cmd for c in '&|<>^%"'):
        parser.error("Unsafe Windows hook path")
    command = subprocess.list2cmdline(cmd) if os.name == "nt" else shlex.join(cmd)
    hook = {"PreInvocation": [{"type": "command", "command": command, "timeout": 5}]}

    ag = json.loads(load_text(config) or "{}")
    events = json.loads(load_text(hooks) or "{}")
    changes = {}
    for path, data, target, value in ((config, ag, ag.setdefault("mcpServers", {}), server),
                                      (hooks, events, events, hook)):
        if "cogravity" not in target:
            target["cogravity"] = value
            changes[path] = fmt(data)
        elif target["cogravity"] != value:
            parser.error(f"Conflicting cogravity entry in {path}")

    rules = load_text(ignore)
    entries = ["/.cogravity/"] + [
        "/" + path.relative_to(root).as_posix() for path in changes if not path.exists()]
    for entry in entries:
        if entry not in rules.splitlines():
            rules += ("\n" if rules and not rules.endswith("\n") else "") + entry + "\n"

    write(ignore, rules)
    cogravity.connect(root).close()
    for path, text in changes.items():
        write(path, text)
    print(f"Antigravity MCP ready in {config}")


if __name__ == "__main__":
    main()
