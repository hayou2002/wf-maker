# sources.json 字段

新建工作流使用 `recipe: 1`，字段、版本策略和本机证据见 [初始化与复验](readiness.md)。以下为旧配方的兼容说明，仅用于读取与迁移。不得把旧配置状态复制到新配方。

`sources.json` 是工作流的依赖清单：机器读路径、来源、版本和哈希，`environment.md` 是它的人类可读版。手改后跑一次 `wf.py env` 刷新清单。

```json
{
  "workflow": "wf-例子",
  "title": "例子",
  "route": "一句话场景关键词,供全局路由使用",
  "status": "draft",
  "created": "2026-01-01",
  "updated": "2026-01-01",
  "schema": 2,
  "maker": "0.0.6",
  "reviewed": "2026-01-01",
  "env_digest": "…",
  "system": [
    {
      "name": "LibreOffice",
      "purpose": "PPTX 逐页渲染与双端视觉核验",
      "version": "24.8+",
      "url": "https://www.libreoffice.org/download/",
      "install": "winget install --id TheDocumentFoundation.LibreOffice -e",
      "check": "soffice --version"
    }
  ],
  "sources": [
    {
      "name": "oil-plan",
      "mode": "reference",
      "source": {
        "kind": "github",
        "repo": "owner/repo",
        "subpath": "skills/oil-plan",
        "commit": "41b4f858",
        "version": "0.9.3",
        "url": "https://github.com/owner/repo/tree/main/skills/oil-plan",
        "install": "npx --yes skills add owner/repo --skill oil-plan",
        "root": "library",
        "rel": "oil-plan"
      },
      "recorded": "2026-01-01",
      "digest": "sha256:…",
      "files": { "SKILL.md": "sha256:…" },
      "uses": "阶段 2：写方案",
      "dependency": "core",
      "route_role": "阶段分流",
      "required": true,
      "credentials": "需要什么、放在哪",
      "config": "需要用户本人定什么",
      "config_where": "~/.oil-dev/preferences.md",
      "config_status": "needs-setup"
    }
  ]
}
```

- `mode`：`reference` 引用、`bundle` 内置、`inline` 只写步骤（记一笔「这个技能不参与」）。由插件提供、本机技能目录里没有的技能也记成 `inline`，`source` 写成 `{"kind": "plugin", "provider": "插件名"}`，只进环境清单，不比对哈希。
- `snapshot`：仅用于「明知有 GitHub 上游仍要内置」的例外；`true` 表示确认做不跟上游同步的快照。`check` 对内置了副本（`bundle` 或自定义 `vendor`）又没这个标记的 GitHub 来源直接报阻断。
- `bundle`：没有公开安装来源时的默认做法；内置副本随工作流分发，`deps --portable` 不再要求外部来源。内置前排除 `.env`、私钥和凭据文件，并把真实 IP、主机名、账号改成占位符。
- `source.root` + `source.rel`：技能根目录代号加相对路径。不写绝对路径，换机器时由脚本重新解析。
- `source.repo` / `source.subpath`：上游仓库和技能在仓库里的位置。没有 GitHub 来源时至少写 `source.url` 或 `source.install`。
- `source.commit` / `source.version`：登记时的上游提交或版本。`commit` 用于 `deps` 比较最新提交；`version` 用于和本机技能版本对照。
- `source.url`：给人看的来源页，技能页、发布页或文档页都行。
- `source.install`：自定义安装命令；`deps --fix` 会用它。GitHub 来源没写时，脚本会生成 `npx --yes skills add ...`。
- `source.private: true`：私有依赖，不随工作流分发；环境清单会标「私有依赖」，`deps --portable` 不把它算来源缺失。
- `digest` 与 `files`：登记当时的内容哈希，`check` 靠它报漂移。`inline` 不记哈希。
- `bundle`：内置时额外记录 `dir`、`entry`、`excluded`、`rewrites`、`digest`。
- 文件多过 60 个时只存 `file_count`，不存逐文件哈希，输出仍然够用。

- `route`：一句场景关键词，`wf.py route` 用它生成全局 `AGENTS.md` 的「场景 → 工作流」列表。不写长描述。
- `schema` / `maker` / `reviewed`：工作流结构版本、最后一次审阅它的 maker 版本、审阅日期。`audit` 用它们判断待刷新 / 待盖章，`stamp` 负责写入。
- `system`：不是技能、但流程离不开的本机专用工具。只写 LibreOffice、FFmpeg、Windows-MCP、DSH、Hana 这类专用件；Git、Node.js、Python、浏览器、SSH 等通用运行时不登记。每项写 `name` / `purpose` / `version` / `url` / `install` / `check`；可选 `latest` 写一条能打印最新版本的命令。`wf.py env` 会生成「系统依赖」表，刷新环境清单时不会丢。没有系统依赖就不写这个字段。
- `dependency`：依赖级别，只能是 `core`、`conditional`、`optional`、`host` 或 `private`。`core` 缺失阻塞完整工作流，`conditional` 只在命中路径时阻塞，`optional` 可以降级，`host` 由宿主配置，`private` 不进入公共包。
- `route_role`：该依赖承担的路由或阶段职责，例如阶段分流、任务交接或真实验收。
- `required`：机器可读的阻塞标记。默认由 `dependency` 推导，显式填写时用于记录特殊门禁。
- `config` / `config_where` / `config_status`：需要用户本人配置的事项、记在哪、是否已完成。`config_status` 只写 `needs-setup` 或 `done`；结果写进工作流 `habits.md`、本机偏好或项目 `AGENTS.md`，不改上游技能文件。
- `history`：可选；每次实质改动一条 `{date, version, reason}`，由 `wf.py bump --reason` 追加。只记决定，不抄 diff。
- 工作流级的同类字段放在 `sources.json` 顶层，用 `wf.py config <工作流> --needs "..." --where "..."` 登记；环境清单里渲染成 `(工作流)` 一行。
