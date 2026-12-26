---
name: cogravity-setup
description: Set up Antigravity's CoGravity MCP when the user identifies this project as a collaboration with Codex, e.g. “这是和codex合作的项目”, or requests Antigravity-side setup.
---

Use the active project root and a trusted `j169476/cogravity` checkout. Find the checkout via `COGRAVITY_HOME` or this skill's parent directories. If missing, locate the local clone or ask for its path.

Run with a stable Python 3.11+ using absolute paths.

```sh
python -I -B "<skill>/scripts/setup.py" "<checkout>" "<project>"
```

Keep the MCP and binding hook project-local. Leave Codex and Sidecar unchanged. Stop on conflicts. Skip the dual-client installer.

Use the server name printed by setup. Check that its `mail_status` reports role `antigravity` and `workspace` matches the active project before reading or sending. If the server is missing or belongs to another project, reload the project MCP configuration. For a local check, run `python -I "<checkout>/cogravity.py" status antigravity "<project>"`.

Only a separate `绑定邮箱` message in a single-project chat triggers the hook. Then check `mail_status` and `mail_inbox`. Keep handoffs in brief English.
