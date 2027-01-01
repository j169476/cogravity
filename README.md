# CoGravity

A local, many-to-many MCP mailbox for Codex Desktop and Antigravity App. Each registered conversation has its own project address, inbox and reminders. Python 3.11+ · [MIT](LICENSE).

同一台电脑上的 Codex Desktop 和 Antigravity App 共用项目通讯录。每个对话可以向同端、跨端的一个或多个对话发信。正文保存在工作区的 `.cogravity/mail.db`，提醒只包含固定查信提示。一个项目只需一个 Sidecar。

## 快速安装

需要 Python 3.11 或更高版本、支持 `codex queue` 的 Codex CLI 和支持 Sidecar 的 Antigravity App。仅依赖 Python 标准库，已在 Windows 上测试。安装器先从 PATH 查找 Codex。在 Windows 上，如果 PATH 中没有可用版本，还会查询当前用户安装的 Codex 桌面应用。

任选一种方式安装。将 `D:\projects\my-app` 换成两个桌面端要共用的项目目录。

**下载稳定版**　从 [GitHub Releases](https://github.com/j169476/cogravity/releases/latest) 下载 `CoGravity-*.zip`，解压到长期保留的目录。在包含 `install.py` 的目录打开 PowerShell，运行以下命令。

```powershell
python install.py "D:\projects\my-app"
```

**使用 Git**　在 PowerShell 中依次运行以下命令。

```powershell
git clone https://github.com/j169476/cogravity.git
cd cogravity
python install.py "D:\projects\my-app"
```

安装会更新目标项目的 MCP 配置和 Antigravity 用户级 Sidecar 设置。两个客户端会从解压或克隆的目录启动 MCP。要先在 CoGravity 自身目录里试用，运行 `python install.py` 即可。

### 一次授权，后续项目从任一端安装

如果希望两个桌面端可以自动查信和发信，在这台电脑上首次安装或升级时运行一次以下命令。

```powershell
python -I -B install.py --remember "D:\projects\my-app"
```

这会为当前项目和以后通过同一份 CoGravity 安装的项目保存三项工具授权。**`mail_status` 查看状态和通讯录，`mail_inbox` 读取并标记已读，`mail_send` 向项目联系人发信**。来信可能触发模型调用并产生用量。自动授权不包含改绑、命令执行、文件操作或其他服务。普通安装默认不新增这些授权。

新项目只要运行一次 `python install.py "D:\projects\another-app"`，或从任一端运行新版 `cogravity-setup` 技能，就能配齐双方 MCP、钩子和 Sidecar。旧项目也可逐个执行同一命令升级。安装器不会遍历其他目录。单端技能若明确加上 `--only`，仍然只配置当前端。已暂停提醒的项目需要明确运行完整安装器才能恢复。

- Codex 仅将本项目的 `cogravity` 设为 [启动时必须连接的 MCP](https://developers.openai.com/codex/mcp/)，用每个工具的 `approval_mode` 记住三项授权。其他服务继续使用原启动方式。如果删除 Python 或移动 CoGravity 安装目录，项目可能无法启动 Codex 会话。请先恢复路径，或移除项目 `.codex/config.toml` 中标记 `# CoGravity automatic` 的行。
- Antigravity 使用 [`tools.<tool>.eager`](https://antigravity.google/docs/mcp/) 预先注册这三个工具，省去首次读取工具定义的步骤。工具定义会占用少量上下文。在用户设置中按实际服务名和工具名分别添加 [MCP 允许规则](https://antigravity.google/docs/permissions/)，不添加通配符。规则按名称匹配，请勿在其他项目中复用同名服务。已有的禁用、询问和拒绝规则仍生效。
- 本机选择保存在 `~/.cogravity/automation.json`，仅对同一安装目录和这三项工具生效。普通重装不会恢复手工删除的授权。换电脑时重新运行一次带 `--remember` 的命令，使用新机器的本地路径，不要复制旧的权限文件或对话 ID。
- `python install.py --forget "D:\projects\my-app"` 停止新项目自动配置，并撤销安装器为指定项目增加的授权和 Codex 必需连接设置。原有授权、其他项目、邮件和绑定会保留。要撤销其他项目，请分别运行该命令。仅暂停提醒用 `--disable`。

首次打开项目信任工作区、审查新钩子、选择两端的收件对话仍由用户完成。选定后，重启应用无需重新绑定。已经打开的旧对话需重新加载 MCP 配置。自动配置不会启动已退出的桌面应用。

**从 1.x 升级**时，先结束在途工作并备份各工作区的 `.cogravity` 目录。更新仓库后，用原来的 Python 对每个项目重新运行完整安装命令，重载双方 MCP、钩子和 Sidecar。首次打开数据库时会在事务中把旧的两端分别映射到 `C01` 和 `A01`，保留原对话、邮件编号、回复关系和投递状态。旧版无法正确路由新版邮件，请勿混用进程。单独执行 `git pull` 不会更新 Sidecar 的独立脚本副本或 Antigravity 的身份钩子。

## 在一个 Antigravity App 中同时使用多个项目

每个项目使用独立的 Antigravity MCP 名称和绑定钩子名。默认名称为 `cogravity-<12 位十六进制标识>`，由规范化的工作区完整路径生成，与该项目原有的 Sidecar ID 一致。两个项目即使文件夹同名，也会得到不同的名称。Codex 端继续使用 `cogravity`，已有的 Codex 钩子仍指向原服务。

要在已经升级的项目中单独配置 Antigravity 侧的工作区 MCP 和钩子，请在 CoGravity 仓库中用原来的 Python 分别运行以下命令。这些命令不会更新 Codex 和 Sidecar。

```powershell
python -I -B skills/antigravity/cogravity-setup/scripts/setup.py . "D:\projects\app-a" --only
python -I -B skills/antigravity/cogravity-setup/scripts/setup.py . "D:\projects\app-b" --only
```

安装器只迁移与当前项目启动命令和参数匹配的旧条目。已手动改名的同一服务会沿用原名。遇到冲突时，请先检查 `.agents/mcp_config.json` 和 `.agents/hooks.json` 中的脚本及工作区路径。独立复制过 Antigravity 安装技能的用户也应更新该技能的 `scripts/setup.py`。

重新加载两个项目的 [Antigravity MCP 配置](https://antigravity.google/docs/mcp/)，在各自对话里调用 `mail_status`。确认 `role` 为 `antigravity`，`workspace` 与当前目录一致，两个项目的 `workspace_id` 不同。如果路径不符，请先停止收发并检查所选服务。手工指定的服务别名可以与 `workspace_id` 不同。

## 第一次使用

1. 在两个桌面端手动打开并信任同一个本地文件夹。若安装时对话已经打开，请重新加载工作区的 MCP 配置或新建对话。
2. 在每个参与的主对话中单独发送 **绑定邮箱**，也可以发送 **绑定邮箱，主程** 之类的命令来指定别名。重复登记保留原编号；重新指定别名可以改名。**解绑邮箱** 只停用当前对话，保留历史和编号，同一对话可以恢复登记。
3. 说「查看 CoGravity 通讯录」，核对当前邮箱、联系人和职责。Codex 地址以 C 开头，Antigravity 地址以 A 开头。别名优先，其次使用可取得的对话标题、AI 建议的名称，最后回退到编号。Sidecar 每三分钟尝试通过 [thread/read](https://learn.chatgpt.com/docs/app-server) 同步已登记 Codex 对话的标题，不加载聊天正文。Antigravity 桌面标题目前无法可靠获取，使用别名或 AI 建议名称。
4. 在用户授权的协作范围内，发件对话可按名称、职责和平台选人。收件人查信后自行决定处理工作、回复原作者、给其他人写新邮件，或结束交流。

### 四个对话的最小验收

分别绑定主程、测试、前端和美术后，可以在主程对话里发出下面这条请求，观察四个对话如何自行交接。

> 请和前端讨论一个邮箱管理界面。先同时通知前端和测试，让前端自行联系美术确定视觉风格。收到前端的方案后，请汇总给测试评估，最后向我报告。只讨论方案，不修改文件。

也可以用下表逐步检查每条收发路径。

| 对话 | 操作 | 预期结果 |
| --- | --- | --- |
| Codex 主程 | 「通知测试和前端，版本已就绪」 | 同端测试与跨端前端各收一份，读信互不影响 |
| Antigravity 前端 | 「请美术准备图标」 | 同端美术只收到前端的新信 |
| Antigravity 美术 | 「回复刚才那封信，图标已完成」 | 仅前端收到回信 |
| Antigravity 前端 | 「回复主程最初那封信，资源已整合」 | 仅主程收到回信 |

安装器把两端各自的 `cogravity-mail` 工作流技能放到本机技能目录，保留已存在的自定义版本。技能不会创建额外的常驻对话。

### 让工作中的 Codex 自动收到提醒

在 Codex 桌面端打开目标项目，进入 **设置 → Hooks（钩子）**，或在输入框附近选择 **Review hooks**。确认来源是项目的 `.codex/hooks.json`，四项都调用 `cogravity` 的 `mail_turn_hook`，再审查并信任。CLI 可用 `/hooks`。只需在首次启用或定义变更后审查，未信任时仍可通过普通队列收信。[Codex 钩子说明](https://learn.chatgpt.com/docs/hooks)

- `UserPromptSubmit` 记录已绑定对话开始工作。`PostToolUse` 在工具返回时检查未读邮件，合并成一条固定查信提示交给当前回合。无需逐封点击「引导」。钩子只传事件名、会话和回合 ID，提示不包含信件正文，也不会把邮件标成已读。
- 如果 Codex 正在长时间推理或等待工具返回，提醒会等到下一个可用的工具返回点。若一直没有工具调用，`Stop` 或 `Interrupt` 会让仍未读的邮件回到普通队列。异常退出后，10 分钟没有新钩子事件也会恢复排队。
- 可用 `mail_status` 查看 `codex_turn_active`。工作中始终为 false 时，请确认钩子已信任、当前对话已绑定，且 Codex 已加载新版 CoGravity MCP。

每封新邮件末尾自动附上 “No reply needed if you're done.”，不占正文额度。双方可以用简短英文继续讨论，自行决定何时停止。没有轮次上限，持续互发会消耗模型额度。

收发需要登记当前对话。对面从未登记过邮箱时，省略收件人会暂存给对面首个地址，登记后再提醒。已经有多个活跃对端时，应指定收件人。每个地址独立查收，历史只包含本对话收发的邮件。同一工作区的本地程序仍可直接访问明文数据库，请勿在邮件里放密钥。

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
| mail_bind | 仅 Codex。用请求的 threadId 登记本对话。可提供用户别名 name、AI 建议名称 suggested_name 和职责 description，unbind=true 停用。 |
| mail_send | body 为 1 至 6000 字。to 可以是编号、唯一名称或数组，如 `["C02","A01"]`。去重后每人一封，各有邮件编号。收件人冲突、无效或包含自己时整批取消。省略 to 时按 reply_to 回复自己所收邮件的原发件人，或投递到唯一对端。 |
| mail_inbox | 每次取本邮箱最早三封未读。more 为真时继续取。history=true 浏览个人收发历史，不改已读状态。可用 next_before_id 作为下次的 before_id。 |
| mail_status | self 是当前邮箱，contacts 是本项目通讯录。返回 workspace、workspace_id、提醒心跳、个人未读和最近五封发件状态。Antigravity 可在登记时补充空缺的 suggested_name、description。时间为 UTC。 |
| mail_turn_hook | 仅供 Codex 的项目钩子自动调用。 |

## 提醒机制和排查

Antigravity App 管理的 Sidecar 在应用沙盒外运行。它每两秒检查当前工作区邮箱的待提醒记录，可合并同一收件方的多封来信。它发送固定提示，不传递邮件正文，不打开网络端口。收到消息可能触发一次模型调用。要持续收取主动提醒，请保持 Antigravity App 运行。

- `in_turn` 表示已向当前回合提供查信提示。空闲时或钩子不可用时，通过 [codex queue --resume](https://learn.chatgpt.com/docs/cli/reference) 排队。`queued` 表示已入队，若本机守护进程无法恢复对话，打开该对话后再查收。
- 如果整批邮件在提醒送达前已被查收，Sidecar 会用入队回执里的对话和消息 ID，通过本机 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 的实验性队列接口检查该对话的排队内容。它只尝试撤回 ID 和固定提示均匹配的条目，不保存队列正文。`withdrawn` 表示撤回成功。已开始执行、被编辑、旧版没有回执或接口不可用时，原记录保持 `queued`，仍可能出现迟到的空提醒。
- Antigravity 使用 [Sidecar 的 agentapi send-message](https://antigravity.google/docs/sidecars/) 提醒指定对话，submitted 表示命令已提交。在单工作区主对话中，[PreInvocation 与 PreToolUse](https://antigravity.google/docs/hooks/) 分别处理登记和调用时的身份注入。不要手填或转发 mailbox_key。缺少身份时不会自动使用最近活跃的邮箱。
- pending 表示等待绑定、投递或重试。明确失败最多尝试三次，failed 后重新绑定可重试。uncertain 表示命令超时或进程中断，请手动查收以免重复提醒。skipped 表示提醒前邮件已经被查收。read_at 记录收件端实际调用工具取信的时间。
- 如果 sidecar_seen_recently 为 false，请检查 Antigravity App 是否在运行、对应 Sidecar 是否启用。
- Codex 更新后，Sidecar 会按顺序检查配置路径、PATH 和 Windows 当前用户的 `OpenAI.Codex` 安装目录。它用 `codex queue --help` 确认支持 `--thread`、`--message` 和 `--resume`，只在进程内缓存可用路径。文件消失、被替换或投递失败后，下次投递会重新查找。桌面端常规更新后无需重新安装 CoGravity 或重新绑定邮箱。
- 若 `mail_status.self` 为空，请确认对话已登记并重新加载 [Codex 项目 MCP](https://developers.openai.com/codex/mcp/) 或 [Antigravity 工作区 MCP](https://antigravity.google/docs/mcp/) 和钩子。旧版 Codex 若不提供 threadId，需要更新客户端才能按对话收发。

每次安装只影响选择的工作区和它的用户级 Sidecar。邮箱文件是本地明文数据库，请按自己的项目数据管理。邮件应视为协作资料，涉及执行命令、修改文件或对外发送的信息仍需遵循用户授权。

## 贡献者

| 贡献者 | 在 CoGravity 中的工作 |
| --- | --- |
| [Ning_Yi](https://github.com/j169476) | 项目作者与维护者，设计多对多协作流程，组织实测并发布版本。 |
| [Codex](https://openai.com/codex/) | AI 协作开发，参与邮箱路由、提醒机制、安装升级和回归测试。在四对话联测中担任主程与测试。 |
| [Antigravity](https://antigravity.google/) | AI 协作验证，在四对话联测中担任前端与美术，完成同端委派、方案整合与跨端回信。 |

## 许可证

[MIT](LICENSE) © 2026 Ning_Yi
