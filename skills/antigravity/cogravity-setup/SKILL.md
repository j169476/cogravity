---
name: cogravity-setup
description: Set up Antigravity's CoGravity MCP when the user identifies this project as a collaboration with Codex, e.g. “这是和codex合作的项目”, or requests Antigravity-side setup.
---

Use the active project root and a trusted `j169476/cogravity` checkout. Find the checkout via `COGRAVITY_HOME` or this skill's parent directories. If missing, locate the local clone or ask for its path.

Run with a stable Python 3.11+ using absolute paths.

```sh
python -I -B "<skill>/scripts/setup.py" "<checkout>" "<project>"
```

By default this sets up Antigravity only. If the user has already enabled automatic setup for this local checkout, the same command configures both clients, hooks and Sidecar with the saved permissions. Run it once from either client. Append `--only` for an Antigravity-only request. Stop on conflicts.

Only append `--remember` with explicit consent to save automatic setup for this and future projects. It allows both clients to check status, read and mark mail, and send mail using CoGravity. It does not approve binding, desktop trust prompts or unrelated actions. On a new computer, obtain that consent once before enabling automatic setup.

Use the server name printed by setup. Check that its `mail_status` reports role `antigravity` and `workspace` matches the active project before reading or sending. If the server is missing or belongs to another project, reload the project MCP configuration. For a local check, run `python -I "<checkout>/cogravity.py" status antigravity "<project>"`.

For a single-project chat, the user can send `绑定邮箱` or `绑定邮箱，别名` as a separate message. Verify the registered address in `mail_status.self` and check `mail_inbox`. Each chat keeps its own address.
