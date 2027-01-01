---
name: wf-maker
description: "创建、审计、翻新、迁移、恢复私人工作流资产、分享前检查或退役 wf- 工作流时先走这条：管理依赖、验证与回滚。用户说「做成工作流」「整理成一套流程」「更新/检查某个工作流」「工作流体检/清理」「这个技能能不能删/改名」，或直接打 wf- 时使用。不用于执行工作流业务；单个 Skill 建设交给 oil-skill-creator。"
license: MIT
metadata:
  version: "0.0.20"
---

# wf-maker

把反复要走的流程做成 `wf-` 工作流 Skill：只写「先做什么、再做什么、用哪个技能、哪里必须停」，技能正文不抄，只登记引用。原技能更新后工作流仍有效，`check` 会报漂移。

任何 `wf-` 工作流的更新默认走本技能的维护流程：Git 或 `snapshot` → 改 → `check` → `validate`，不直接改文件了事。本技能自身的改动同样适用。

## 第一次用

在 wf-maker 目录跑 `py -3 scripts/wf.py roots`；运行只依赖 Python 3。`validate` / `snapshot` / `bump` 复用 `oil-skill-creator`，没装时只做创建与 `check`，并明确告诉用户哪一步没跑。改完先确认新会话读到了新版本。

## 系统骨架

整合或审计多个工作流时，先读[系统骨架与专业特性地图](references/system-spine.md)。它规定共享接口的唯一所有者和不可压平的专业核心。普通业务任务不进入 Maker 热路径，Maker 只负责工作流资产的创建、维护、审计和回滚。

## 选路径

| 用户要什么 | 走哪条 | 先读 | 到哪停 |
| --- | --- | --- | --- |
| 「创建成工作流 skill」 | 先查重 → 定档 → 轻量或完整创建流程 | [fusion-rules.md](references/fusion-rules.md) | 大纲确认；完整档再加融合表确认 |
| 「看看工作流有没有跟上 maker」 | 盘点 `audit` | [lifecycle.md](references/lifecycle.md) | 给待刷新 / 待盖章清单，不动内容 |
| 「更新 / 检查某个工作流」 | 维护 | [maintenance.md](references/maintenance.md) + [evaluation.md](references/evaluation.md) | 报漂移与建议，等用户点名改哪条 |
| 「这个技能能不能删 / 改名」 | 体检 | [governance.md](references/governance.md) | 给引用关系与影响，不动手 |
| 「给工作流配助手 / 维护角色模板」 | 核实角色、更新提示、同步模板 | [Agent 模板与助手](references/agent-templates.md) | 分别确认配置保存与实际行为 |

## 先做架构判断

Maker 负责工作流架构。创建或翻新前先读 [架构取舍](references/fusion-rules.md) 和 [双阶段参考设计](references/reference-design.md)，分别处理创建期参考与运行期参考。用实际任务决定直接办理、工具化、改旧或新建。领域陌生或跨专业时，先查 [Pathfinder 原版索引](assets/pathfinder/INDEX.md)，按需读领域指南。与用户讨论目标、关键取舍和可观察结果，沿用大纲确认，不另加关卡。

## 工作流优化契约

翻新已有工作流时，先按[工作流优化契约](references/optimization-contract.md)记录改前样本、根因层、预期行为、证据、反例和恢复路径。每条改动都要回答“它改变了哪个可观察行为”，不能只增加原则或改写措辞。能由测试、脚本、类型、结构或状态归属稳定阻止的问题，优先上移到这些层。工作流正文只保留领域判断、调度、交接和无法机械化的停点。改完按 L0→L1→L2→L3 验证，最后记录错误上移建议和是否值得长期保留。

已有规则把一种方法写成唯一答案，或准备把经验写入工作流时，按[结果与自由度](references/outcome-method.md)选择判断依据、操作与对照案例。沿用优化契约，不为小改多填表。

## 开工前：先查重

创建前先看现有工作流，避免做出第二条并行路径：

```bash
# 在 wf-maker 目录下运行
py -3 scripts/wf.py route        # 打印现有「场景 → 工作流」
py -3 scripts/wf.py scan --match "关键词"
py -3 scripts/wf.py overlap wf-xxx
```

- 已有工作流能覆盖：优先扩它，说明加哪一阶段，不新建。
- 只沾一点边：新建，并在描述里写清边界与排除。
- 两个工作流会抢同一句话：只留一个主入口，另一个写进备注或收窄触发词。
- 描述改过就先跑 `trigger`，不要等真实任务里才发现抢场景。

工作流只写调度和交接：什么时候派谁、交出什么、怎么验收；角色专属的完整执行规范放对应子 Agent 配置或技能本体，不在每次任务包里重复。工作流还要写清自己的运行时参考入口、触发条件、使用方式和降级路径。公共 `environment.md` 是工作流的通用运行配方，私人资产只保存环境增量，不复制或替代公共配方。

需要配套助手时读[内置 Agent 提示词模板与正式助手](references/agent-templates.md)。按直接使用和协作使用区分职责，协作时默认规划，授权后定点处理难题。正式助手与模板分别验收。

## 定档

- 轻量：单场景、≤5 阶段、只挂 0–2 个技能；走「大纲 → 生成登记 → 自检」，不写融合表、不配脚本、不强制完整盲测。
- 完整：多场景、有分支、≥3 个技能或要交接；走完整五步，并做触发测试与盲测。
- 拿不准按轻量走；步骤变多、分支变复杂再升完整档。判据见 [fusion-rules.md](references/fusion-rules.md)。

## 能力分工

建设或调整专业参考库时，按[双阶段参考设计](references/reference-design.md)把阶段判断、用户说法和专业术语连到同一原作；区分[仅供阅读与可执行能力](references/reference-libraries.md)。已有证据足够就直接做。

先找出工作流靠哪些方法、工具或专业技能完成任务。按[四类职责](references/readiness.md)组织核心专业能力、专项专业能力、关联工作流和可选增强。只列实际用到的部分。保留原有专业方法与质量标准，合并重复调度。降低核心等级或移除前，写清谁承接，并用原任务验证。

## 创建：轻量

1. **先跑真实任务，再出大纲**：最好先在不加载本 Skill 的情况下把同一件真实任务跑通，记录实际步骤、返工点、判断标准和失败处理；再从用户描述和相关技能提炼 3–5 个阶段，每阶段只写目标、产出、大概用哪个技能。先问清起止、几种情况和谁在用。
2. **生成登记**：`wf.py new` 建骨架，或阶段已想清时用 `wf.py build --spec` 一次生成；规格内的依赖自动登记，补录用 `link`，必须写清来源（`--repo` / `--url` / `--install`），私人配置写入独立增量。
3. **自检**：复用构建检查结果，手工改动后再跑 `check --strict` + `validate`；判据和停点可先留待补项，转正前补齐；没补完就保持 `draft`。

写完大纲停下等用户确认，再进第 2 步。

## 创建：完整

1. **先跑真实任务，再出大纲**：先在不加载本 Skill 的情况下把真实任务跑通，记录步骤、返工、判断标准、失败处理和真正跑过的命令；按职责建立至少一个阶段，超过九段检查是否拆分，每阶段写清接手、交出、判据、停点。`SKILL.md` 只留阶段表，`playbook.md` 先按阶段写全。写完停下等确认。
2. **查参考与候选**：先跑 `scan --match "reference-library 参考库"` 找本机共享库，没有就跳过；按核心、条件性、可选分级，另记提供方式。提到的技能、路径、命令先实测，没跑过标「未验证」。主路由必需的技能登记为核心依赖，分支必需的技能登记为条件依赖，不能按普通可选资料处理。
3. **定融合方式**：默认引用；有 GitHub 上游不内置，确需快照才加 `--snapshot`；插件提供的只登记来源。已有大纲确认的取舍直接沿用，只把新增的关键分歧交给用户。
4. **生成登记**：`wf.py build --spec` 一次生成并自检，规格见 [workflow-spec.example.json](assets/workflow-spec.example.json)；手工补依赖用 `link` / `bundle`，每个依赖写清「是什么、从哪来、什么版本、怎么装、怎么验、属于哪类、缺失怎么处理」；重复动作用 `script new`，复用已有脚本用 `script attach`；场景 SOP 只在用户点名时加进工作流的 sops 子目录。
5. **自检收尾**：完整档保留独立案例，用 `wf.py evidence <工作流>` 查验记录；按「验证分四层」做 L0–L3；只跑 `check` / `validate` 不算通过。再做一次体系回看：新内容是不是放在最顺的位置、有没有重复或体量超线；见 [lifecycle.md](references/lifecycle.md)。

融合取舍见 [fusion-rules.md](references/fusion-rules.md)；文件结构与写作要求见 [workflow-format.md](references/workflow-format.md)。

## 验证分四层

按 L0 结构 → L1 冷启动 → L2 典型任务 → L3 真实环境逐层验证；只跑 `check` / `validate` 不算通过。触发测试、盲测、文档消融和证据模板见 [evaluation.md](references/evaluation.md)。

## 文档分层

默认把每阶段的接手、步骤、交出、判据、停点写进 `playbook.md`；超过 300 行或同类经验已在两个以上工作流重复时，才升级索引模式。索引模式、SOP、体量与可达性规则统一见 [workflow-format.md](references/workflow-format.md) 和 [lifecycle.md](references/lifecycle.md)，本文件只留入口。

## 维护

- **发版**：本地先验证并记变更，仅上传 GitHub 前 `bump` 一次，补丁号满 100 进位；只读检查、`stamp`、`link` / `env` 不升版。
- **新增或优化内容**：先看用户在哪一步会更容易做对。按[价值与保留审计](references/evaluation.md)选择保留、补充、合并、重组、分层或精简。以任务结果、易用性和关键能力是否保留验收，不追求字数下降。
- **改流程**：Git 或 `snapshot` → 改 → `check` → `validate`；阶段变化同步阶段表、playbook、habits、aftercare、README。
- **漂移**：`check` 只报告；读变更后问用户哪几条要改，不自动同步。
- **同步**：新配方默认 latest，固定版本必须说明原因。主动查新用 `deps <工作流> --refresh --write`，收口用 `check <工作流> --sync`。仅查询不改安装基线。
- **治理**：每月 `audit`；季度或每 10 次深审；90 天未审提示；`stamp` 前按 [usability.md](references/usability.md) 做对应档位试用。
- **脚本过时、隐藏 / 删除 / 回滚、来源与体量**：见 [maintenance.md](references/maintenance.md)。

## 文件治理

工作流不规定业务目录，但必须让文件有固定去处：源文件 / `docs/` / `work/` / `outputs/` / `_temp/` 五区；工作流目录只放技能文件。工作流产物同样按五区：交付物进 `outputs/`，过程进 `work/`，临时进 `_temp/`。新建或翻新时在 `SKILL.md` 留一节、在收口阶段加一条；日志与版本记录（`CHANGELOG.md`、`docs/开发日志.md`、`docs/决策.md`）和清理边界见 [file-governance.md](references/file-governance.md)。

## 授权边界

- 可直接做：新建工作流、改内容、登记引用、刷新清单、生成脚本骨架、跑检查、审阅后盖章。
- 先说影响再确认：隐藏技能、删除工作流、覆盖已有技能、改动技能管理器勾选、用 `route --write` 改全局 `AGENTS.md`。
- `route` 不带 `--write` 先打印；把将写入的差异给用户看过再写。
- 密钥值永不写进工作流、清单、对话或日志；环境清单只写「需要什么、放在哪」。

## 重点强调与约束

- C1 重复反馈先查失效原因和适用范围，按 [反馈归属](references/constraints.md) 处理。
- C2 删除、覆盖、发布、改全局 `AGENTS.md`：先说明影响再动手。
- C3 密钥值不进工作流、清单、对话或日志。
- C4 技能正文不抄进工作流，只登记引用；内置只做快照。
- C5 依赖必须可复现：来源、版本、安装、检查写全；无公开来源优先内置并清私人信息；只写本机路径不算。
- C6 缺依赖先装再开工：首次 `--bootstrap` 全量探测；之后用到发现缺失再 `--need`，装好复查通过再继续。
- C7 依赖级别必须明确：`core` 缺失阻塞完整工作流，`conditional` 只在命中路径时阻塞，`optional` 允许降级，`provider_type` 单列提供方式，私人增量不进公共包。
- C8 环境状态必须区分已安装、已配置和已验证。只登记来源或看到文件存在，不能证明工作流已经完整可用。

创建、换机和更新时按[初始化与复验](references/readiness.md)执行。先读公共环境配方，按宿主逐项实测并留本地证据。规则变更用 `impact` 查受影响的工作流，再查各自 `deps --status`。

个人映射、习惯与专项资料按[私人资产与独立发行](references/sops/assets.md)合并。仅在明确授权后同步、发布。执行约束见 [constraints.md](references/constraints.md)。

## 分工

- 单个 Skill 的创建、评审与整改归 `oil-skill-creator`；本技能复用它建骨架、跑校验、改前快照、改后升版。
- 大纲按 `oil-plan` 的做法：先对话对齐，出人看得懂的方案，停下等确认。
- 工作流里的业务步骤归工作流自己；本技能负责流程、依赖、脚本和边界。
- 工作流之间不内置对方整包。需独立分享时，可按[共享参考维护](references/shared-knowledge.md)携带许可允许的只读知识；维护、升级或分享前用 `scripts/check_shared.py` 核对。
- `wf-agent-team` 只在复杂任务、可并行且边界清楚时按需使用；简单任务、同文件强耦合、方向未定不扩队，业务工作流不默认派遣。

## 资源导航

**创建与结构**：[Agent 模板](references/agent-templates.md) · [workflow-format.md](references/workflow-format.md) · [fusion-rules.md](references/fusion-rules.md) · [writing.md](references/writing.md) · [reference-libraries.md](references/reference-libraries.md) · [双阶段参考设计](references/reference-design.md) · [file-governance.md](references/file-governance.md)

**评估与维护**：[evaluation.md](references/evaluation.md) · [maintenance.md](references/maintenance.md) · [optimization-contract.md](references/optimization-contract.md) · [system-spine.md](references/system-spine.md) · [regression-scenarios.md](references/regression-scenarios.md) · [usability.md](references/usability.md) · [lifecycle.md](references/lifecycle.md) · [governance.md](references/governance.md)

**来源、依赖与记录**：[sources.md](references/sources.md) · [dependencies.md](references/dependencies.md) · [constraints.md](references/constraints.md) · [changelog.md](references/changelog.md)

**专项 SOP**：[高效优化](references/sops/index.md)：以 Pathfinder、pstack 的 8 个 Skill 与 Oil Book 为参照，优化工作流或 Agent 提示词。
