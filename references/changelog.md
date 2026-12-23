# wf-maker 版本记录

版本体系统一从 `0.0.1` 起算；这里只记 maker 自身的实质改动。

## 本地开发中（基于 0.0.13）

- 合并独立恢复、私人增量、分享检查与阶段路由。
- 新配方按依赖等级和提供方式分别登记，默认 latest，保留带理由的 pinned。
- 初始化与独立检查器共用本机验证记录，支持按需复验与上一可用版本追溯。

## 0.0.13

增加依赖级别与路由职责字段。

## 0.0.12

新增「高效优化」专项 SOP 与通用 Agent 提示词参照，明确九个 Skill 与 Oil Book 的条件用法，并将其接入工作流入口。

## 0.0.11

更新首页和 SVG 头图，以资料归档演示直接使用、只读委派和授权处理难点的验收方式。

## 0.0.10

新增[配套助手规程](agent-templates.md)，分别管理角色提示词、内置模板和项目说明，区分配置回读与行为验证。

## 0.0.9

- 新增严格依赖同步审计 `check <工作流> --sync`：只读核对来源缺失、版本/commit/摘要证据、已装文件漂移、派生环境清单与登记不一致、内置副本区分。复用 `check`，不加新命令或第二份登记表；不自动重算或信任新摘要。
- `bump --write` 写入前检查目标工作流的环境清单；清单与登记不同步时拒绝写入，要求先跑 `env`。
- 修正 `refresh_env` 日期顺序：先定 `updated` 再渲染，清单日期与 `sources.json` 一致；默认 `check` / `deps` 与旧工作流登记保持兼容。
- 升版按需查新，支持 `deps --refresh --write`，记录本机和上游版本，保留已验证基线。

## 0.0.8

- 增加架构取舍、独立与交接验收、反馈归属和可执行规则反例。借鉴 pstack 的 reframe、in-your-own-words、poteto-mode、swarm、blast-radius、create-verification-skill、automate-me、no-prose，不加载其整套运行规则。
- 内置 Pathfinder 原始索引、领域指南和 MIT 许可。增加资料自检、影响分析与行为记录检查。旧规格可继续使用。

## 0.0.7

- 把 `maintenance.md` 拆成「变更与回滚」+ `evaluation.md`（内容评估、重叠、触发、盲测、四层验证、证据）；`maintenance.md` 从 312 行降到约 205 行。
- 新增 `wf.py overlap`：按 `title + description + route` 做中英文短语重叠检查，列出兄弟工作流和共享词。
- 新增 `wf.py trigger`：生成 `evals/trigger-queries.json` 正例/负例模板；`check` 会提示描述变更后测试过期。
- 新增「触发测试、盲测模板、评测证据、先制造失败再写规则、自动/人工判据、派发阶段字段」；轻量档不再强制完整盲测。
- 收紧入口：`SKILL.md` 从 148 行压到约 123 行，README 从十二条原则压到六条、命令表只留核心入口；统一版本进位口径，补首次上手与回滚步骤。
- 融合规则改为 CLI/API + Skill 优先，MCP/App 只在没有 CLI、授权更省事或官方只提供 MCP 时使用。
- 回归测试 75 条通过，新增 overlap / trigger / 描述边界 / 测试过期检查等 7 条用例。

## 0.0.6

- 创建前增加「先跑真实任务，再固化」：没跑通的流程先不写成 Skill；记录返工、判断标准和失败处理后再提炼阶段。
- 新增「验证分四层」：L0 结构、L1 冷启动、L2 典型任务、L3 真实环境；只跑 `check` / `validate` 不再算通过。
- 好用检测增加无历史子 Agent 盲测；维护流程增加「文档消融」，用三组对照判断长文档是否值得保留。
- 版本规则改为每个维护批次只 +0.0.1，补丁号满 100 进位（`0.1.99 → 0.2.0`），并增加 `bump` 自动进位。
- `workflow-spec` 增加 `non_goals`，生成的 `SKILL.md`、`playbook.md` 和 `README.md` 都会写「本期不做」。
- 明确 `SKILL.md` 给 Agent、`README.md` 给人；补首次上手的依赖提示、凭据边界、角色规范归属和弱模型拆分规则。
- 补 `non_goals`、版本进位与脚手架测试。

## 0.0.5

- 场景 SOP 明确「正文讲流程、同名文件夹存经验」：`sops/<场景>.md` 只留步骤、判据、停点、失败处理；字段口径、命令、模式库、模板和案例放 `sops/<场景>/`。
- 约定 `00-index.md` 作为文件夹入口（≤20 行），编号跟 SOP 步骤对齐，单文件 ≤120 行，正文 ≤150 行；不预建空文件夹。
- `check` 新增 SOP 目录检查：缺入口、索引死链、正文/文件超行、孤立文件夹。
- 补 5 条回归测试，全部通过。

## 0.0.4

- 新增 `deps` 依赖体检：缺失、版本不符、可更新、来源缺失；`--bootstrap` 首次全量探测，`--need` 后续按需补装，`--portable` 分享前检查，`--emit` 生成可分发检查器。
- 新增「首次主动、后续按需」使用模型：首次检查后把状态记到本机，之后同一份依赖清单不重复全量扫描；齐全时默认静默，只有真正缺依赖或用到发现缺失时才提醒。
- `deps --fix` 支持逐项确认后自动安装，装完自动复查；非交互环境用 `--yes` 显式批量执行。
- `new` / `build` 默认生成 `scripts/check_deps.py`；旧工作流用 `deps --emit` 补。
- 依赖来源升级为完整登记：`source.repo` / `subpath` / `commit` / `version` / `url` / `install` / `private`；系统依赖补 `version` / `url` / `latest`。
- 新增 `source` 子命令补来源；`link` 支持 `--repo` / `--subpath` / `--url` / `--install` / `--version` / `--private`，本机没装也能先登记来源。
- `check` 增加 `--sources`（只提示）与 `--portable`（来源缺失阻断）；默认不再重复刷来源提示，`audit` 仍会统计。
- 依赖解析在登记路径失效时按名字兜底，安装到别的技能根目录也能找到，避免误报缺失。
- `environment.md` 增加「开工前自检」「来源缺失」两节，并写清首次 `--bootstrap`、后续 `--need` 的用法。
- 文档拆出 [sources.md](sources.md) 与 [dependencies.md](dependencies.md)，`workflow-format.md` 回到 300 行内。
- 明确系统依赖只登记流程专用件（LibreOffice、FFmpeg、Windows-MCP 等），不登记 Git、Node.js、Python、浏览器、SSH 等通用运行时。
- 明确「无公开来源优先内置」：`bundle` 默认排除凭据文件、改写本机路径；内置后仍需人工把真实 IP、主机名和账号改成占位符，私人信息只留本机。
- `source_gap` 把 `bundle` 视为可复现已通过分享检查，不再要求外部安装源。
- `deps --portable` 不再触发安装询问；非交互环境不会因等待确认而崩溃。
- 修正带 `v` 前缀的版本解析（`v24.13.1` 不再被误读成 `13.1`）。
- 回归测试补依赖来源、首次状态、按需检查、检查器编译、`link --repo`、版本解析与内置来源，共 58 条全部通过。

## 0.0.3

- 维护闭环补充「运行时未加载」：文件更新后要确认宿主重新加载了新版本，
  不能只看文件已写入。
- 高频校验失败增加一条：先强制刷新或重启，再判断改动是否有效。

## 0.0.2

- 明确文档分层：默认为完整 playbook；只有内容特别多的工作流，才升级为
  「playbook 索引 + `references/stages/` 细节 + 领域库经验」。
- 新增「索引在前」要求：长文档先写索引，再写详细内容。
- 补充阶段变化同步清单：阶段表、playbook、阶段文档、habits、aftercare、README 一次改完。
- 记录两类高频校验失败：`reference-unreachable` 要求从 `SKILL.md` 可达；
  长 Markdown 表格按整块段落计算，超过 450 字触发 `readability.long-paragraph`。
- 维护流程补充：快照已存在时用 Git 作检查点；同批次只 `bump` 一次，避免二次递增。
- 增加冷热分层：热路径留入口、温细节进阶段文档、冷经验进领域库、模板与脚本进资产目录；
  体量线只作外置信号，不要求删除仍然有用的内容。

## 0.0.1

- 新建与 `build --spec` 默认生成 `references/constraints.md`，并在 `SKILL.md` 增加「重点强调与约束」「文件治理」「维护与治理」三节。
- `build` 规格未写约束时使用两条通用约束（停点不可跳过、事实与证据），不再生成没有约束入口的工作流。
- `playbook.md` 拆到 `references/stages/` 后，`check` 与 `usability` 会合并统计阶段、判据与停点。
- 依赖哈希排除 `sources.json`、README、CHANGELOG、LICENSE、`.gitignore`：盖章只写元数据，不再让所有引用方误报「原技能已改动」。
- 补四条回归测试（脚手架契约三条、元数据不触发漂移一条），共 47 条全部通过。
