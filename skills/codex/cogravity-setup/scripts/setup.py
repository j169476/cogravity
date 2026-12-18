"""Configure only the current project's Codex mailbox."""
import argparse
import json
from pathlib import Path
import sys
import tomllib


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
    from install import PYTHON, load_text, write

    config = root / ".codex" / "config.toml"
    ignore = root / ".gitignore"
    for path in (config, ignore):
        if path.resolve() != path:
            parser.error(f"Refusing linked file: {path}")

    server = {"command": PYTHON, "args": ["-I", str(source / "cogravity.py"), "serve", "codex", str(root)]}
    text = load_text(config)
    current = tomllib.loads(text).get("mcp_servers", {}).get("cogravity")
    if current is None:
        text += ("\n" if text else "") + "[mcp_servers.cogravity]\n"
        for key, value in server.items():
            text += f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        tomllib.loads(text)
    elif current != server:
        parser.error(f"Conflicting cogravity entry in {config}")

    rules = load_text(ignore)
    entries = ["/.cogravity/"]
    if not config.exists():
        entries.append("/.codex/config.toml")
    for entry in entries:
        if entry not in rules.splitlines():
            rules += ("\n" if rules and not rules.endswith("\n") else "") + entry + "\n"

    write(ignore, rules)
    cogravity.connect(root).close()
    write(config, text)
    print(f"Codex MCP ready in {config}")


if __name__ == "__main__":
    main()
