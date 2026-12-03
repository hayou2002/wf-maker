---
name: wf-maker
description: "把日常反复出现的工作做成 wf- 开头的工作流 Skill,并负责它的更新与体检。遇到这类事先走本技能:出大纲 → 停一下等确认 → 查参考库与相关技能 → 定融合方式 → 生成骨架并登记。触发场景:用户说「帮我创建成一个工作流 skill」「把这几步串成一套流程」「整理成工作流」「更新或检查某个工作流」「这个技能能不能删或改名」,或直接打 wf-。不用于执行工作流本身的业务;单个 Skill 的创建与整改交给 oil-skill-creator。"
license: MIT
metadata:
  version: "0.13.0"
---

# wf-maker

把反复要走的流程做成 `wf-` 工作流 Skill：只写「先做什么、再做什么、用哪个技能、哪里必须停」，技能正文不抄，只登记引用。原技能更新后工作流仍有效，`check` 会报漂移。

任何 `wf-` 工作流的更新默认走本技能的维护流程：Git 或 `snapshot` → 改 → `bump` → `check` → `validate`，不直接改文件了事。

## 选路径

| 用户要什么 | 走哪条 | 到哪停 |
| --- | --- | --- |
| 「创建成工作流 skill」 | 脚手架五步 | 大纲确认、融合表确认、骨架生成完 |
| 「更新 / 检查某个工作流」 | 维护 | 报漂移与建议，等用户点名改哪条 |
| 「这个技能能不能删 / 改名」 | 体检 | 给引用关系与影响，不动手 |

## 先定档

| 档 | 什么时候 | 怎么走 |
| --- | --- | --- |
| 轻量 | 单场景、不超过 5 阶段、只挂一两个技能 | 大纲 → 登记 → 校验；不写融合表、不配脚本 |
| 完整 | 跨多个技能、有分支、长期用或交给别人 | 完整五步：大纲 → 参考 → 融合表 → 生成登记 → 自检 |

拿不准先按轻量走；步骤变多、分支变复杂再升完整档。判据见 [fusion-rules.md](references/fusion-rules.md)。

## 场景 SOP 可选

通用 SOP 就是工作流主体。只有特定场景需要偏离或补细节时，才在工作流的 sops 子目录加一份，配 `index.md` 和 `_template.md`。用户点名场景才加；SOP 不进 `sources.json`。

## 脚手架五步

### 1. 先出大纲

从用户描述、相关技能和项目 `AGENTS.md` 提炼 5–9 个阶段，每阶段只写目标、产出、大概用哪个技能。

- **先对话再落笔**：用两三个问题问清起止、几种情况、谁在用；答不上来先写轻量版给他改。
- 大纲写进工作流 `playbook.md`，`SKILL.md` 只留阶段表；不写命令和判据。
- 用日常话写；专业名词在 playbook 配解释。
- 动手前核实技能装了、路径存在、命令跑过；没跑过标「未验证」。
- 写完停下，等用户确认大纲。

### 2. 查参考库，列相关技能

先查参考库，再做技能粗筛。项目已有实现和官方能力优先；小任务不强制联网。

- 区分资料、能力、服务、项目工具；登记 API 不等于已配置。
- 按「直接复用 → 按需接入 → 仅作参考 → 必要新写」分类。
- 每条外部结论记来源、费用、许可、配置条件和验证状态；未知写未知，凭据只写位置。

```bash
py -3 <wf-maker>/scripts/wf.py scan --match "<关键词>"
py -3 <wf-maker>/scripts/wf.py scan --match "<关键词>" --deep
```

`--deep` 会读正文和 references，用于判断「这个技能能不能接这一步」。输出只留必用、可选、无关三档，并写清来源。

### 3. 定融合方式

| 方式 | 什么时候用 | 代价 |
| --- | --- | --- |
| 引用 | 有上游来源、还会更新 | 原技能一变，`check` 报出来 |
| 内置 | 没有可靠来源，必须跟着走 | 是快照，靠 `check` 两侧比对 |
| 只写步骤 | 不需要那个技能 | 工作流自己写清做法 |
| 插件登记 | 技能由插件提供 | 只登记来源与用途，不比对哈希 |
| 参考库引用 | 需要按问题查资料或服务 | 只登记库与检索入口 |

有 GitHub 上游时 `bundle` 会直接拒绝，让你改走 `link`；确需断网快照才加 `--snapshot`，并在 `sources.json` 记 `snapshot: true`。`check` 会抓历史漏网。

同一件事有两个技能都能做时，只登记主用的那个，另一个写进 playbook 备注。判断见 [fusion-rules.md](references/fusion-rules.md)。

### 4. 生成、登记与脚本

阶段和判据想清楚后，用 JSON 规格一次生成骨架：

```bash
py -3 <wf-maker>/scripts/wf.py build --spec <规格.json>
```

规格示例见 [workflow-spec.example.json](assets/workflow-spec.example.json)。它生成 `SKILL.md`、`playbook.md`、`habits.md`、`README.md`、`environment.md` 和额外文件，并自动跑检查。

手工登记依赖：

```bash
py -3 <wf-maker>/scripts/wf.py link wf-名字 <技能> --uses "阶段 N：做什么"
py -3 <wf-maker>/scripts/wf.py link wf-名字 <技能> --provider <插件名> --uses "阶段 N"
py -3 <wf-maker>/scripts/wf.py bundle wf-名字 <技能> --uses "阶段 N"
```

脚本是工作流的一等能力，不只是文字步骤。确定、重复、可验证的动作优先生成脚本，让 AI 只回读结论：

```bash
py -3 <wf-maker>/scripts/wf.py script new wf-名字 --name quick_check --purpose "检查什么" --kind detector
py -3 <wf-maker>/scripts/wf.py script attach wf-名字 --skill <引用技能> --entry scripts/xxx.py --purpose "复用它的脚本"
```

`script new` 生成脚本骨架；`script attach` 把引用技能里已有的脚本登记给工作流复用。接手前就有的旧脚本在 `sources.json` 里标 `contract: legacy`：不因缺结论行阻断，但仍查明文密钥。脚本契约、退出码和登记字段见 [workflow-format.md](references/workflow-format.md#脚本与检测器)。

### 5. 自检收尾

```bash
py -3 <wf-maker>/scripts/wf.py check wf-名字 --strict
py -3 <wf-maker>/scripts/wf.py validate wf-名字
py -3 <wf-maker>/scripts/wf.py route --write <全局 AGENTS.md>
```

- `check` 查大纲缺项、技能漂移和脚本契约；`validate` 查结构。
- `--strict` 逐阶段查「判据」和「停点」，缺口算阻断。
- 大纲没补完就还是 `draft`，不要说「做好了」。
- 收尾最多列三条接下来可补的事；有参考库时用真实问题验证一次检索。

## 维护

- **发版**：`bump` 后同步 GitHub Release（tag `vX.Y.Z`）。
- **更新内容**：先评内容质量与重叠，再决定安装 / 提炼 / 取样 / 仅链接；见 [maintenance.md](references/maintenance.md#更新内容)。
- **漂移**：`check` 报哪个技能变了，读变更后问用户「哪几条要跟着改」，不自己改。
- **改工作流**：先 `snapshot`，改完 `bump`，再跑 `check` 和 `validate`。
- **脚本过时**：先分类——世界出问题按剧本处理、环境缺件补环境、旧假设失效才改脚本；见 [maintenance.md](references/maintenance.md)。
- **隐藏 / 反查**：`links <技能>` 看引用关系，再 `hide <技能> --agent <宿主>`；不带 `--apply` 只打印。
- 完整流程见 [maintenance.md](references/maintenance.md)。

## 授权边界

- 可直接做：新建工作流、改内容、登记引用、刷新清单、生成脚本骨架、跑检查。
- 先说影响再确认：隐藏技能、删除工作流、覆盖已有技能、改动技能管理器勾选。
- 密钥值永不写进工作流、清单、对话或日志；环境清单只写「需要什么、放在哪」。

## 分工

- 单个 Skill 的创建、评审与整改归 `oil-skill-creator`；本技能复用它建骨架、跑校验、改前快照、改后升版。
- 大纲按 `oil-plan` 的做法：先对话对齐，出人看得懂的方案，停下等确认。
- 工作流里的业务步骤归工作流自己；本技能负责流程、依赖、脚本和边界。
- 工作流之间只交接输入、产出和验收责任，不互相内置。
- `wf-agent-team` 只有用户明确点名才进入；业务工作流不得主动提议或默认派遣。

## 资源导航

- [workflow-format.md](references/workflow-format.md)：文件结构、`sources.json` 字段、触发描述、写作与版本规则。
- [fusion-rules.md](references/fusion-rules.md)：定档、大纲提炼、候选筛选、融合方式。
- [maintenance.md](references/maintenance.md)：快照、升版、脚本过时、隐藏、恢复、删除。
- [reference-libraries.md](references/reference-libraries.md)：参考库与技能、服务、习惯、项目档案的边界。
