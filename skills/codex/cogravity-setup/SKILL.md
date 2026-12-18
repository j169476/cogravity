---
name: cogravity-setup
description: Set up Codex's CoGravity MCP when the user identifies this project as a collaboration with Codex or Antigravity (AG), e.g. “这是和codex合作的项目”, or requests Codex-side setup.
---

Use the active project root and a trusted `j169476/cogravity` checkout. Find the checkout via `COGRAVITY_HOME` or this skill's parent directories. If missing, locate the local clone or ask for its path.

Run with a stable Python 3.11+ using absolute paths.

```sh
python -I -B "<skill>/scripts/setup.py" "<checkout>" "<project>"
```

Leave Antigravity and Sidecar unchanged. Stop on conflicts. Skip the dual-client installer.

From the project root, check `codex mcp get cogravity` and `mail_status`. If MCP needs a reload, verify with `python -I "<checkout>/cogravity.py" status codex "<project>"`.

Only on a separate `绑定邮箱` request, call `mail_bind`. If unavailable, run `python -I "<checkout>/cogravity.py" bind-codex codex "<project>"` in that chat's terminal. Check `mail_inbox`. Keep handoffs in brief English.
