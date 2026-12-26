"""Configure only the current project's Antigravity mailbox and binding hook."""
import argparse
from pathlib import Path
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
    from install import antigravity_config, load_text, write

    ignore = root / ".gitignore"
    if ignore.resolve() != ignore:
        parser.error(f"Refusing linked file: {ignore}")
    try:
        name, changes = antigravity_config(root)
    except ValueError as exc:
        parser.error(str(exc))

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
    print(f"Antigravity MCP {name} ready in {root / '.agents' / 'mcp_config.json'}")


if __name__ == "__main__":
    main()
