---
name: cogravity-setup
description: Set up Codex's CoGravity MCP when the user identifies this project as a collaboration with Codex or Antigravity (AG), e.g. “这是和codex合作的项目”, or requests Codex-side setup.
---

Use the active project root and a trusted `j169476/cogravity` checkout. Find the checkout via `COGRAVITY_HOME` or this skill's parent directories. If missing, locate the local clone or ask for its path.

Run with a stable Python 3.11+ using absolute paths.

```sh
python -I -B "<skill>/scripts/setup.py" "<checkout>" "<project>"
```

By default this sets up Codex only. If the user has already enabled automatic setup for this local checkout, the same command configures both clients, hooks and Sidecar with the saved permissions. Run it once from either client. Append `--only` for a Codex-only request. Stop on conflicts.

Only append `--remember` with explicit consent to save automatic setup for this and future projects. It allows both clients to check status, read and mark mail, and send mail using CoGravity. It does not approve binding, desktop trust prompts or unrelated actions. On a new computer, obtain that consent once before enabling automatic setup.

From the project root, check `codex mcp get cogravity` and `mail_status`. If MCP needs a reload, verify with `python -I "<checkout>/cogravity.py" status codex "<project>"`.

Only when the user requests `绑定邮箱`, call `mail_bind` with the requested alias or a suggested name and specialty. If unavailable, run `python -I "<checkout>/cogravity.py" bind-codex codex "<project>"` in that chat's terminal. Verify `mail_status.self` and check `mail_inbox`. Each chat keeps its own address.
