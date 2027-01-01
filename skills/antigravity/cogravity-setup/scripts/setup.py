"""Set up the Antigravity mailbox, or both clients after an explicit opt-in."""
import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("project", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--only", action="store_true", help="Configure Antigravity only")
    mode.add_argument("--remember", action="store_true", help="Remember automatic mail setup for both clients")
    args = parser.parse_args()
    source = args.checkout.resolve(strict=True)
    root = args.project.resolve(strict=True)
    if not root.is_dir() or not all((source / f).is_file() for f in ("install.py", "cogravity.py")):
        parser.error("Expected a CoGravity checkout and an existing project directory")

    sys.path.insert(0, str(source))
    import cogravity
    from install import antigravity_config, install_mail_skill, load_text, setup_pair, write

    ignore = root / ".gitignore"
    if ignore.resolve() != ignore:
        parser.error(f"Refusing linked file: {ignore}")
    try:
        if not args.only and setup_pair(root, Path.home(), remember=args.remember):
            return
        name, changes = antigravity_config(root)
    except (ValueError, OSError, RuntimeError) as exc:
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
    install_mail_skill(Path.home(), "antigravity")
    print(f"Antigravity MCP {name} ready in {root / '.agents' / 'mcp_config.json'}")


if __name__ == "__main__":
    main()
