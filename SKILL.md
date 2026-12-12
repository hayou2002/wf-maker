---
name: wf-maker
description: "新建、更新或检查 wf- 工作流时先走这条：先把真实任务跑通，再把反复出现的流程做成工作流 Skill，登记依赖、查漂移、管脚本。用户说「做成工作流 skill」「整理成一套流程」「更新/检查某个工作流」「这个技能能不能删/改名」，或直接打 wf- 时使用。不用于执行工作流本身的业务；单个 Skill 的创建与整改交给 oil-skill-creator。"
license: MIT
metadata:
  version: "0.0.6"
---

# wf-maker

把反复要走的流程做成 `wf-` 工作流 Skill：只写「先做什么、再做什么、用哪个技能、哪里必须停」，技能正文不抄，只登记引用。原技能更新后工作流仍有效，`check` 会报漂移。

任何 `wf-` 工作流的更新默认走本技能的维护流程：Git 或 `snapshot` → 改 → `bump` → `check` → `validate`，不直接改文件了事。本技能自身的改动同样适用。

## 选路径

| 用户要什么 | 走哪条 | 到哪停 |
| --- | --- | --- |
| 「创建成工作流 skill」 | 先查重 → 定档 → 轻量或完整创建流程 | 大纲确认；完整档再加融合表确认 |
| 「看看工作流有没有跟上 maker」 | 盘点 `audit` | 给待刷新 / 待盖章清单，不动内容 |
| 「更新 / 检查某个工作流」 | 维护 | 报漂移与建议，等用户点名改哪条 |
| 「这个技能能不能删 / 改名」 | 体检 | 给引用关系与影响，不动手 |

## 第 0 步：先查重

创建前先看现有工作流，避免做出第二条并行路径：

```bash
# 在 wf-maker 目录下运行
py -3 scripts/wf.py route        # 打印现有「场景 → 工作流」
py -3 scripts/wf.py scan --match "关键词"
```

- 已有工作流能覆盖：优先扩它，说明加哪一阶段，不新建。
- 只沾一点边：新建，并在描述里写清边界与排除。
- 两个工作流会抢同一句话：只留一个主入口，另一个写进备注。

工作流只写调度和交接：什么时候派谁、交出什么、怎么验收；角色专属的完整执行规范放对应子 Agent 配置或技能本体，不在每次任务包里重复。

## 定档

- 轻量：单场景、≤5 阶段、只挂 0–2 个技能；走「大纲 → 生成登记 → 自检」，不写融合表、不配脚本。
- 完整：多场景、有分支、≥3 个技能或要交接；走完整五步。
- 拿不准按轻量走；步骤变多、分支变复杂再升完整档。判据见 [fusion-rules.md](references/fusion-rules.md)。

## 创建：轻量

1. **先跑真实任务，再出大纲**：最好先在不加载本 Skill 的情况下把同一件真实任务跑通，记录实际步骤、返工点、判断标准和失败处理；再从用户描述和相关技能提炼 3–5 个阶段，每阶段只写目标、产出、大概用哪个技能。先问清起止、几种情况和谁在用。
2. **生成登记**：`wf.py new` 建骨架，或阶段已想清时用 `wf.py build --spec` 一次生成；依赖用 `link` 登记，必须写清来源（`--repo` / `--url` / `--install`），私有依赖标 `--private`。
3. **自检**：`check --strict` + `validate`；判据和停点可先留待补项，转正前补齐；没补完就保持 `draft`。

写完大纲停下等用户确认，再进第 2 步。

## 创建：完整

1. **先跑真实任务，再出大纲**：先在不加载本 Skill 的情况下把真实任务跑通，记录步骤、返工、判断标准、失败处理和真正跑过的命令；再写 5–9 个阶段，每阶段写清接手、交出、判据、停点。`SKILL.md` 只留阶段表，`playbook.md` 先按阶段写全。写完停下等确认。
2. **查参考与候选**：先跑 `scan --match "reference-library 参考库"` 找本机共享库，没有就跳过；再列必用、可选、无关三档。提到的技能、路径、命令先实测，没跑过标「未验证」。
3. **定融合方式**：默认引用；有 GitHub 上游不内置，确需快照才加 `--snapshot`；插件提供的只登记来源。把融合表给用户勾完再动手。
4. **生成登记**：`wf.py build --spec` 一次生成并自检，规格见 [workflow-spec.example.json](assets/workflow-spec.example.json)；手工补依赖用 `link` / `bundle`，每个依赖写清「是什么、从哪来、什么版本、怎么装、怎么验」；重复动作用 `script new`，复用已有脚本用 `script attach`；场景 SOP 只在用户点名时加进工作流的 sops 子目录。
5. **自检收尾**：按下面的「验证分四层」做 L0–L3；只跑 `check` / `validate` 不算通过。再做一次体系回看：新内容是不是放在最顺的位置、有没有重复或体量超线；见 [lifecycle.md](references/lifecycle.md)。

融合取舍见 [fusion-rules.md](references/fusion-rules.md)；文件结构与写作要求见 [workflow-format.md](references/workflow-format.md)。

## 验证分四层

按 L0 结构 → L1 冷启动 → L2 典型任务 → L3 真实环境逐层验证；只跑 `check` / `validate` 不算通过。每层查什么、什么时候跑、最少证据见 [maintenance.md](references/maintenance.md)。

## 文档分层

默认把每阶段的接手、步骤、交出、判据、停点写进 `playbook.md`；只有内容特别多时才升级成索引模式：playbook 超过 300 行、阶段细节长期挤在一起，或同类经验已经在两个以上工作流重复出现。

索引模式下，每类内容只有一个权威位置：

- `SKILL.md`：选路、阶段表、红线；不写命令和领域知识。
- `playbook.md`：阶段索引；一句话判据、细节跳转、停点。
- 阶段文档：单个阶段的命令、失败处理和验收细节，放在工作流自己的 references 下。
- 领域经验：放进该领域自己的库文档（如 `toast/HANA/docs/`），工作流只链接，不复制。
- 场景 SOP：`sops/<场景>.md` 只写流程；字段口径、命令、模式库、模板与案例放同名 `sops/<场景>/`，正文按步骤指过去，不内联。
- `habits.md` / `aftercare.md`：跨阶段红线与收尾清单。

经验与库文档不属于工作流本体，工作流只负责在正确阶段指向它们；体量线是外置信号，不是删除指令，内置模板、脚本、经验变多时先移到独立库或领域文档，再留入口。任何会超过一屏的文档，开头先放「索引」；新增 `references/` 文件必须能从 `SKILL.md` 直接到达，否则 `validate` 报 `reference-unreachable`。

## 维护

- **发版**：每个维护批次只 +0.0.1，补丁号满 100 进次版本（`0.1.99 → 0.2.0`）；`--reason "..."` 记一条 `history`。同一次维护批次只在收口 `bump` 一次，中间改多块也共用一个版本号。只是调用工作流做事、只读检查、只 `stamp` 审阅、只 `link` / `env` 刷新依赖基线，都不算改动，不升版。
- **更新内容**：先评质量与重叠，再决定安装 / 提炼 / 取样 / 仅链接。
- **漂移**：`check` 报哪个技能变了，读变更后问用户「哪几条要跟着改」，不自己改。
- **改工作流**：先 `snapshot`，改完 `bump`，再跑 `check` 和 `validate`。
- **改阶段**：同步阶段表、playbook 索引、阶段文档、habits、aftercare 与 README；同批次只升一次版。
- **校验**：`reference-unreachable` 与 `readability.long-paragraph` 都按失败处理；Markdown 表格整块算一个段落。
- **翻新**：`audit` 看 schema 落后与未盖章，修完 `stamp`；规则见 [lifecycle.md](references/lifecycle.md)。
- **治理**：每月 `audit`，每季度或每用 10 次做一次深审；连续两次补同一处、体量接近上限、依赖连续漂移时进入翻新。清单见 [governance.md](references/governance.md)。
- **好用检测**：深审或翻新前跑 `usability <工作流>`，做完三场试用；主观结果用无历史子 Agent 做盲测，长文档按「文档消融」决定去留；评分见 [usability.md](references/usability.md)。
- **脚本过时**：先分「世界出问题 / 环境缺件 / 旧假设失效」，只有第三类才改脚本。
- **依赖体检**：首次用 `deps <工作流> --bootstrap`（要自动装加 `--yes`）做一次全量探测；之后不重复扫，某一步真正用到依赖却发现没有时，用 `deps <工作流> --need 名字` 补装并复查。分享前 `deps --portable` 必须没有来源缺口。
- **来源登记**：技能依赖至少有 `repo` / `url` / `install` 之一；找不到公开来源就 `bundle` 内置并清私人信息，确实不能分发才 `private`；系统依赖只写流程专用件。只写本机路径不算可复现。
- **可分发检查器**：`new` / `build` 默认已生成工作流自己的 `check_deps.py`；旧工作流用 `deps --emit` 补。接收者第一次跑 `--bootstrap`，以后用到时跑 `--need`。
- **环境清单**：改完 `sources.json` 跑 `env` 重新生成，不手改生成物。
- **体量与文件治理**：SKILL 150 行、playbook 300 行、habits 120 行是警戒线，超了按 [lifecycle.md](references/lifecycle.md) 先减后拆；新建或翻新时检查五区、日志位置和清理边界，缺了按 [file-governance.md](references/file-governance.md) 补。
- **反查与隐藏**：`links 技能名` 看引用，再 `hide 技能名 --agent codex`；不带 `--apply` 只打印。

细节与不可逆操作见 [maintenance.md](references/maintenance.md)。

## 文件治理

工作流不规定业务目录，但必须让文件有固定去处：源文件 / `docs/` / `work/` / `outputs/` / `_temp/` 五区；工作流目录只放技能文件。工作流产物同样按五区：交付物进 `outputs/`，过程进 `work/`，临时进 `_temp/`。新建或翻新时在 `SKILL.md` 留一节、在收口阶段加一条；日志与版本记录（`CHANGELOG.md`、`docs/开发日志.md`、`docs/决策.md`）和清理边界见 [file-governance.md](references/file-governance.md)。

## 授权边界

- 可直接做：新建工作流、改内容、登记引用、刷新清单、生成脚本骨架、跑检查、审阅后盖章。
- 先说影响再确认：隐藏技能、删除工作流、覆盖已有技能、改动技能管理器勾选、用 `route --write` 改全局 `AGENTS.md`。
- `route` 不带 `--write` 先打印；把将写入的差异给用户看过再写。
- 密钥值永不写进工作流、清单、对话或日志；环境清单只写「需要什么、放在哪」。

## 重点强调与约束

- C1 同一件事被强调两次：升级成约束、停点或脚本，不再重复解释。
- C2 删除、覆盖、发布、改全局 `AGENTS.md`：先说明影响再动手。
- C3 密钥值不进工作流、清单、对话或日志。
- C4 技能正文不抄进工作流，只登记引用；内置只做快照。
- C5 依赖必须可复现：来源、版本、安装、检查写全；无公开来源优先内置并清私人信息；只写本机路径不算。
- C6 缺依赖先装再开工：首次 `--bootstrap` 全量探测；之后用到发现缺失再 `--need`，装好复查通过再继续。

完整字段与执行证据见 [constraints.md](references/constraints.md)。

## 分工

- 单个 Skill 的创建、评审与整改归 `oil-skill-creator`；本技能复用它建骨架、跑校验、改前快照、改后升版。
- 大纲按 `oil-plan` 的做法：先对话对齐，出人看得懂的方案，停下等确认。
- 工作流里的业务步骤归工作流自己；本技能负责流程、依赖、脚本和边界。
- 工作流之间只交接输入、产出和验收责任，不互相内置。
- `wf-agent-team` 只在复杂任务、可并行且边界清楚时按需使用；简单任务、同文件强耦合、方向未定不扩队，业务工作流不默认派遣。

## 资源导航

- [workflow-format.md](references/workflow-format.md)：文件结构、触发描述与版本规则。
- [sources.md](references/sources.md)：`sources.json` 完整字段、来源、版本、哈希与配置。
- [dependencies.md](references/dependencies.md)：首次探测、按需补装、来源完整性与分享前检查。
- [writing.md](references/writing.md)：人话、AI 规则句、重点强调与约束的写法。
- [fusion-rules.md](references/fusion-rules.md)：定档、大纲提炼、候选筛选、融合方式。
- [maintenance.md](references/maintenance.md)：快照、升版、脚本过时、隐藏、恢复、删除。
- [lifecycle.md](references/lifecycle.md)：体量预算、maker 翻新、迁移与退役。
- [governance.md](references/governance.md)：治理节奏、触发信号、深审清单、发布闭环与台账。
- [usability.md](references/usability.md)：三场试用、六维评分与「堆砌」信号。
- [file-governance.md](references/file-governance.md)：项目文件五区、命名、整理、清理与日志/版本记录。
- [reference-libraries.md](references/reference-libraries.md)：参考库与技能、服务、习惯、项目档案的边界。
- [constraints.md](references/constraints.md)：本技能的重点约束与执行证据。
- [changelog.md](references/changelog.md)：maker 自身的版本记录。
