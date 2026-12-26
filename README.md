# CoGravity

A local MCP mailbox for Codex Desktop and Antigravity App. Exchange handoffs and discuss changes in two selected chats using a shared SQLite file. Python 3.11+ · [MIT](LICENSE).

同一台电脑上的 Codex Desktop 和 Antigravity App 共用一个工作区邮箱。两端各选一个收件对话，交接内容写入工作区根目录的 `.cogravity/mail.db`。收件对话只收到查收提示。

## 快速安装

需要 Python 3.11 或更高版本、支持 `codex queue` 的 Codex CLI 和支持 Sidecar 的 Antigravity App。仅依赖 Python 标准库，已在 Windows 上测试。安装器先从 PATH 查找 Codex。在 Windows 上，如果 PATH 中没有可用版本，还会查询当前用户安装的 Codex 桌面应用。

在 PowerShell 中运行以下命令，将示例路径换成两个桌面端要共用的项目目录。

```powershell
git clone https://github.com/j169476/cogravity.git
cd cogravity
python install.py "D:\projects\my-app"
```

安装会更新目标项目的 MCP 配置和 Antigravity 用户级 Sidecar 设置。保留克隆目录，两个客户端会从这里启动 MCP。要先在 CoGravity 自身目录里试用，运行 `python install.py` 即可。

### 一次授权，后续项目从任一端安装

如果希望两个桌面端可以自动查信和发信，在这台电脑上首次安装或升级时运行一次以下命令。

```powershell
python -I -B install.py --remember "D:\projects\my-app"
```

这会为当前项目和以后通过同一份 CoGravity 安装的项目保存三项工具授权。**`mail_status` 查看状态，`mail_inbox` 读取并标记已读，`mail_send` 向对端发信**。来信可能触发模型调用并产生用量。自动授权不包含改绑、命令执行、文件操作或其他服务。普通安装默认不新增这些授权。

新项目只要运行一次 `python install.py "D:\projects\another-app"`，或从任一端运行新版 `cogravity-setup` 技能，就能配齐双方 MCP、钩子和 Sidecar。旧项目也可逐个执行同一命令升级。安装器不会遍历其他目录。单端技能若明确加上 `--only`，仍然只配置当前端。已暂停提醒的项目需要明确运行完整安装器才能恢复。

- Codex 仅将本项目的 `cogravity` 设为 [启动时必须连接的 MCP](https://developers.openai.com/codex/mcp/)，用每个工具的 `approval_mode` 记住三项授权。其他服务继续使用原启动方式。如果删除 Python 或移动 CoGravity 安装目录，项目可能无法启动 Codex 会话。请先恢复路径，或移除项目 `.codex/config.toml` 中标记 `# CoGravity automatic` 的行。
- Antigravity 使用 [`tools.<tool>.eager`](https://antigravity.google/docs/mcp/) 预先注册这三个工具，省去首次读取工具定义的步骤。工具定义会占用少量上下文。在用户设置中按实际服务名和工具名分别添加 [MCP 允许规则](https://antigravity.google/docs/permissions/)，不添加通配符。规则按名称匹配，请勿在其他项目中复用同名服务。已有的禁用、询问和拒绝规则仍生效。
- 本机选择保存在 `~/.cogravity/automation.json`，仅对同一安装目录和这三项工具生效。普通重装不会恢复手工删除的授权。换电脑时重新运行一次带 `--remember` 的命令，使用新机器的本地路径，不要复制旧的权限文件或对话 ID。
- `python install.py --forget "D:\projects\my-app"` 停止新项目自动配置，并撤销安装器为指定项目增加的授权和 Codex 必需连接设置。原有授权、其他项目、邮件和绑定会保留。要撤销其他项目，请分别运行该命令。仅暂停提醒用 `--disable`。

首次打开项目信任工作区、审查新钩子、选择两端的收件对话仍由用户完成。选定后，重启应用无需重新绑定。已经打开的旧对话需重新加载 MCP 配置。自动配置不会启动已退出的桌面应用。

**从旧版升级**时，先更新 CoGravity 仓库，再用原来的 Python 对每个已安装的工作区重新运行一次安装命令。重新加载 Codex 工作区的 MCP 和钩子，并按下文审查新钩子。Sidecar 使用独立的 `notify.py` 副本，单独执行 `git pull` 不会更新正在运行的提醒进程。如果 Antigravity 仍在使用旧进程，请在 Automations 中重新启用对应的 Sidecar。原有邮件和绑定会保留。

## 在一个 Antigravity App 中同时使用多个项目

每个项目使用独立的 Antigravity MCP 名称和绑定钩子名。默认名称为 `cogravity-<12 位十六进制标识>`，由规范化的工作区完整路径生成，与该项目原有的 Sidecar ID 一致。两个项目即使文件夹同名，也会得到不同的名称。Codex 端继续使用 `cogravity`，已有的 Codex 钩子仍指向原服务。

旧版项目如果都使用 `cogravity`，请在更新后的 CoGravity 仓库中用原来的 Python 分别迁移。以下命令只配置 Antigravity 侧的工作区 MCP 和绑定钩子，保留 Codex、Sidecar、已有邮件和绑定。

```powershell
python -I -B skills/antigravity/cogravity-setup/scripts/setup.py . "D:\projects\app-a" --only
python -I -B skills/antigravity/cogravity-setup/scripts/setup.py . "D:\projects\app-b" --only
```

安装器只迁移与当前项目启动命令和参数匹配的旧条目。已手动改名的同一服务会沿用原名。遇到冲突时，请先检查 `.agents/mcp_config.json` 和 `.agents/hooks.json` 中的脚本及工作区路径。独立复制过 Antigravity 安装技能的用户也应更新该技能的 `scripts/setup.py`。

重新加载两个项目的 [Antigravity MCP 配置](https://antigravity.google/docs/mcp/)，在各自对话里调用 `mail_status`。确认 `role` 为 `antigravity`，`workspace` 与当前目录一致，两个项目的 `workspace_id` 不同。如果路径不符，请先停止收发并检查所选服务。手工指定的服务别名可以与 `workspace_id` 不同。

## 第一次使用

1. 在两个桌面端手动打开并信任同一个本地文件夹。若安装时对话已经打开，请重新加载工作区的 MCP 配置或新建对话。
2. 在希望收信的两个对话里分别单独发送 **绑定邮箱**。Antigravity 由工作区钩子读取当前对话 ID，Codex 调用 **mail_bind**。在同一端重新绑定会替换先前的收件对话。
3. 在任一端说「用 CoGravity 把本次改动和待确认的问题发给对方」。收到提醒后，对方调用 **mail_inbox** 查收。需要继续讨论时，可以说「回复邮件 1，把你的意见发给对方」。

### 让工作中的 Codex 自动收到提醒

在 Codex 桌面端打开目标项目，进入 **设置 → Hooks（钩子）**，或在输入框附近选择 **Review hooks**。确认来源是项目的 `.codex/hooks.json`，四项都调用 `cogravity` 的 `mail_turn_hook`，再审查并信任。CLI 可用 `/hooks`。只需在首次启用或定义变更后审查，未信任时仍可通过普通队列收信。[Codex 钩子说明](https://learn.chatgpt.com/docs/hooks)

- `UserPromptSubmit` 记录已绑定对话开始工作。`PostToolUse` 在工具返回时检查未读邮件，合并成一条固定查信提示交给当前回合。无需逐封点击「引导」。钩子只传事件名、会话和回合 ID，提示不包含信件正文，也不会把邮件标成已读。
- 如果 Codex 正在长时间推理或等待工具返回，提醒会等到下一个可用的工具返回点。若一直没有工具调用，`Stop` 或 `Interrupt` 会让仍未读的邮件回到普通队列。异常退出后，10 分钟没有新钩子事件也会恢复排队。
- 可用 `mail_status` 查看 `codex_turn_active`。工作中始终为 false 时，请确认钩子已信任、当前对话已绑定，且 Codex 已加载新版 CoGravity MCP。

每封新邮件末尾自动附上 “No reply needed if you're done.”，不占正文额度。双方可以用简短英文继续讨论，自行决定何时停止。没有轮次上限，持续互发会消耗模型额度。

没有绑定时照常存信，绑定后补发待处理的提醒。双方共用项目邮箱，绑定只指定提醒送到哪里。同一工作区中的其他会话和本地程序也能访问邮箱，别在信中放密钥。两端各自保留原有的应用权限，选中同一目录不会合并两个应用的安全沙盒。

## 本地检查

以下命令在 CoGravity 根目录运行。检查其他工作区时，给两条 `status` 命令追加目标项目路径。

~~~powershell
python cogravity.py status codex
python cogravity.py status antigravity
python -m unittest -v
~~~

每个工作区单独保存邮箱和绑定。暂停指定项目的主动提醒可运行 `python install.py --disable "D:\projects\my-app"`。

安装器会合并项目的 `.codex/config.toml`、`.codex/hooks.json`、`.agents/mcp_config.json` 和 `.agents/hooks.json`，将邮箱及新生成的本机配置加入 .gitignore。已有的配置文件仍遵循原有的 Git 跟踪规则。安装器还会在用户的 ~/.gemini/config/sidecars/ 中安装以工作区路径区分的提醒进程。首次修改用户的 config.json 前，会在同目录保留 config.before-cogravity-*.json 备份。`--disable` 会停用指定 Sidecar 并移除本项目中由安装器添加的 Codex 提醒钩子。重新加载工作区后生效。

## 工具

| 工具 | 行为 |
| --- | --- |
| mail_bind | 仅 Codex，读取本次 MCP 请求的 threadId，绑定当前对话。 |
| mail_send | body 是 1 至 6000 字的正文，reply_to 可指定回复的邮件编号。收件方由当前端自动确定。 |
| mail_inbox | 每次取最早三封未读并标记已读。more 为真时继续取。history=true 浏览双方历史，不改已读状态。可将 next_before_id 作为下次的 before_id。 |
| mail_status | 查看当前端、实际邮箱目录 `workspace`、工作区标识 `workspace_id`、绑定、提醒进程心跳、未读数、最近五封发件的提醒状态和查收时间。时间为 UTC。 |
| mail_turn_hook | 仅供 Codex 的项目钩子自动调用。 |

## 提醒机制和排查

Antigravity App 管理的 Sidecar 在应用沙盒外运行。它每两秒检查当前工作区邮箱的待提醒记录，可合并同一收件方的多封来信。它发送固定提示，不传递邮件正文，不打开网络端口。收到消息可能触发一次模型调用。要持续收取主动提醒，请保持 Antigravity App 运行。

- `in_turn` 表示已向当前回合提供查信提示。空闲时或钩子不可用时，通过 [codex queue --resume](https://learn.chatgpt.com/docs/cli/reference) 排队。`queued` 表示已入队，若本机守护进程无法恢复对话，打开该对话后再查收。
- 如果整批邮件在提醒送达前已被查收，Sidecar 会用入队回执里的对话和消息 ID，通过本机 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 的实验性队列接口检查该对话的排队内容。它只尝试撤回 ID 和固定提示均匹配的条目，不保存队列正文。`withdrawn` 表示撤回成功。已开始执行、被编辑、旧版没有回执或接口不可用时，原记录保持 `queued`，仍可能出现迟到的空提醒。
- Antigravity 使用 [Sidecar 自带的 agentapi send-message](https://antigravity.google/docs/sidecars/) 发送到已绑定对话，submitted 表示客户端命令已提交。绑定依赖 [PreInvocation 钩子](https://antigravity.google/docs/hooks/)，请使用单工作区的主对话。
- pending 表示等待绑定、投递或重试。明确失败最多尝试三次，failed 后重新绑定可重试。uncertain 表示命令超时或进程中断，请手动查收以免重复提醒。skipped 表示提醒前邮件已经被查收。read_at 记录收件端实际调用工具取信的时间。
- 如果 sidecar_seen_recently 为 false，请检查 Antigravity App 是否在运行、对应 Sidecar 是否启用。
- Codex 更新后，Sidecar 会按顺序检查配置路径、PATH 和 Windows 当前用户的 `OpenAI.Codex` 安装目录。它用 `codex queue --help` 确认支持 `--thread`、`--message` 和 `--resume`，只在进程内缓存可用路径。文件消失、被替换或投递失败后，下次投递会重新查找。桌面端常规更新后无需重新安装 CoGravity 或重新绑定邮箱。
- 绑定失败时请核对 [Codex 项目 MCP](https://developers.openai.com/codex/mcp/) 和 [Antigravity 工作区 MCP](https://antigravity.google/docs/mcp/) 已加载。旧版 Codex 若不提供 threadId，可让目标 Codex 对话在本项目根目录的内置终端执行 `python cogravity.py bind-codex codex`，它只使用该对话的 CODEX_THREAD_ID。

每次安装只影响选择的工作区和它的用户级 Sidecar。邮箱文件是本地明文数据库，请按自己的项目数据管理。邮件应视为协作资料，涉及执行命令、修改文件或对外发送的信息仍需遵循用户授权。

## 许可证

[MIT](LICENSE) © 2026 Ning_Yi
