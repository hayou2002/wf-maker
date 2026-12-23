# wf-maker

![wf-maker 将真实任务整理为工作流，配套助手可直接交付或受委派出方案](assets/readme/hero.svg)

**把反复要做的事，整理成 Agent 能独立执行、你能验收的工作流。**

比如你每周都要整理一批资料。Maker 会先弄清楚你是想按目录归档，还是要给每条结论找到出处。前者要检查重名和误覆盖，后者要核对来源。明确验收标准后，再决定复用已有 Skill、写一个小脚本，还是创建完整工作流。

**本地开发版** · [环境初始化与复验](references/readiness.md) · [安装](#安装) · [快速体验](#快速体验) · [配套助手](#给工作流配一个助手) · [查看示例规格](assets/workflow-spec.example.json) · [更新记录](references/changelog.md)

## 安装

```bash
npx skills add hayou2002/wf-maker
```

本地开发版使用交付的工作流目录或压缩包，解压后把整个 `wf-maker/` 放进技能目录。命令行工具使用 Python 3。完整校验、快照和升版还需要 `oil-skill-creator`。

## 快速体验

在支持 Skill 的助手里试试这句话。

> 用 wf-maker 把每周整理资料的过程做成工作流。先找能复用的工具，遇到同名文件保留原件。先给我看大纲，等我确认再创建。

也可以进入 wf-maker 目录，先做三项只读检查。Windows 可把 `python3` 换成 `py -3`。

```bash
python3 scripts/wf.py roots
python3 scripts/wf.py check wf-maker --strict
python3 scripts/wf_factory.py --spec assets/workflow-spec.example.json --dry-run
```

## 给工作流配一个助手

> 给资料整理工作流配一个助手。我直接找它时，让它完成归档。其他助手请它帮忙时，先让它规划分类和重名处理规则。

同一个助手，根据谁在调用、允许做什么来决定行动范围。

| 调用场景 | 助手怎么做 | 如何验收 |
| --- | --- | --- |
| 用户直接要求归档 | 规划目录，按授权整理，核对结果 | 原件可找回，同名文件都保留 |
| 主助手委派只读评审 | 找出冲突，给出规则、反例和检查方法 | 文件保持原样，主助手能按方案执行 |
| 协作中授权解决一个难点 | 只处理指定的冲突，交回结果与证据 | 其他目录未变，剩余问题明确 |

Maker 在工作流里保留通用的 `references/templates/AGENTS.md`。正式助手通过宿主的角色管理入口创建或维护。已有角色先备份，只更新获准修改的部分，回读后再同步模板。安装工作流不会自动改动助手。

[查看助手创建与行为验收指南](references/agent-templates.md) · [查看工作流结构](references/workflow-format.md)

## 旧版 0.0.9 行为（仅适用于未迁移配方）

升版按需查新。`wf.py deps wf-xxx --refresh` 可预览，追加 `--write` 登记并生成清单。不会安装新版或改写依赖摘要。

- 维护收口跑 `wf.py check wf-xxx --sync`：只读核对来源缺失、版本/commit/摘要证据、已装文件漂移、派生环境清单和内置副本区分；不自动改登记摘要。
- `bump --write` 先检查目标工作流的环境清单，清单落后就拒绝写入；先 `wf.py env wf-xxx` 再升版。
- 默认 `check` / `deps` 行为不变，旧工作流登记继续可用。

## 0.0.8 新增能力

| 想知道什么 | 怎么用 | 结果怎样解读 |
| --- | --- | --- |
| 陌生领域该注意什么？ | 读 [Pathfinder 索引](assets/pathfinder/INDEX.md)，再选 1–3 份指南 | 从 64 份指南中找专业方法和常见误区，再结合实际材料核实 |
| 改一个 Skill 会影响谁？ | `wf.py impact wf-design` | 列出已登记的直接与间接引用，宿主规则和隐式调用另查 |
| 工作流可以交付了吗？ | `wf.py evidence wf-example` | 核对案例状态和证据文件，实际结果仍须评审 |

完整工作流可在规格里添加 `cases`。生成后，`evals/behavior.json` 中的案例初始状态为 `BLOCKED`。分别试一次直接请求、相近但不应触发的请求，以及上游交接。留下实际结果再标记通过。旧规格不填这个字段也能生成。

## 生成的工作流

```text
wf-<名字>/
  SKILL.md                 触发描述 + 阶段顺序 + 红线 + 停止点
  references/
    playbook.md            默认：每阶段接手、步骤、交出、判据、停点
    evaluation.md          可选：触发、盲测、四层验证与评测证据
    stages/                可选：内容多时按阶段拆出细节
    habits.md              通用习惯与公开注意事项
    constraints.md         用户强调与不可绕过的执行约束
    environment.md         环境清单，由工具生成
    sops/                  可选：特定场景的细化 SOP
  scripts/                 确定、重复、可验证的步骤
  evals/                   可选：trigger-queries.json 与 reviews/
  sources.json             机器读的依赖登记：来源、路径、哈希、用在哪一步
  vendor/<skill>/          没有可靠来源时才内置的快照
```

`SKILL.md` 给 Agent，`README.md` 给人；两边都写的只留一份主源，另一处链接。

## 常用命令

```bash
py -3 scripts/wf.py new wf-xxx --title "标题"
py -3 scripts/wf.py build --spec assets/workflow-spec.example.json
py -3 scripts/wf.py link wf-xxx oil-plan --repo oil-oil/oil-dev-skills --subpath skills/oil-plan --dependency core --uses "阶段 2 定档" --verify "用样例生成带验收标准的方案" --missing "暂停完整规划"
py -3 scripts/wf.py check wf-xxx --strict
py -3 scripts/wf.py validate wf-xxx
py -3 scripts/wf.py overlap wf-xxx          # 查和兄弟工作流抢不抢场景
py -3 scripts/wf.py trigger wf-xxx --write  # 生成触发测试模板
py -3 scripts/wf.py audit                   # 盘点 schema / maker / 审阅日期
py -3 scripts/wf.py usability wf-xxx        # 三场试用卡
py -3 scripts/wf.py stamp wf-xxx --note "确认了什么"
py -3 scripts/wf.py snapshot wf-xxx         # 改前留退路
py -3 scripts/wf.py bump wf-xxx --reason "改了什么" --write
py -3 scripts/wf.py deps wf-xxx --bootstrap # 首次依赖探测
```

完整命令列表看 `py -3 scripts/wf.py --help`。

## 质量证据

结构全绿不等于好用。最少要有一份真实任务记录：

- `overlap` 看描述和兄弟工作流是否抢同一句话。
- `trigger` 生成正例草稿和近邻提示，需自行补齐真实正例和负例各 8–10 条；每条在新会话跑 3 次，正例命中低于 80% 或负例误触发高于 20% 就改描述。
- 完整档再做旧版/新版两个无历史子 Agent 的盲测，最多 1–2 轮；结论写进 `evals/reviews/YYYY-MM-DD-<task>.md`。
- 轻量工作流只做 L0 结构 + 触发测试 + 一个真实任务，不强制六维评分。

方法、评分表和证据模板见 `references/evaluation.md`。

## 维护与发布

- 每个维护批次只 `+0.0.1`，补丁号满 100 进位；只在收口升一次。
- 改前有 Git 用 Git，没有就 `snapshot`；改后 `check` + `validate`，恢复步骤也走同一套退路。`validate` 默认只检查工作流核心，内置副本和扩展资源用 `--full` 才纳入全量诊断，宿主耦合用 `--universal` 显式检查。
- 依赖首次 `--bootstrap`，之后按需 `--need`；分享前 `--portable` 检查来源记录，不要求扩展资源完成所有宿主适配；维护收口用 `check <工作流> --sync` 核对依赖登记与环境清单同步。
- 版本变化写 `references/changelog.md`；工作流自己的变化写 `sources.json` 的 `history`。

## 同系列

- [wf-hana-app](https://github.com/hayou2002/wf-hana-app)：Hana 扩展应用开发
- [wf-github-ops](https://github.com/hayou2002/wf-github-ops)：本地 Git 整理与 GitHub 上传
- [wf-design](https://github.com/hayou2002/wf-design)：网页、界面、交互与视觉设计
- [wf-office](https://github.com/hayou2002/wf-office)：Word、PPT 与办公文档
- [wf-vibecode](https://github.com/hayou2002/wf-vibecode)：日常 Vibe Coding
- [wf-study](https://github.com/hayou2002/wf-study)：学习与备考
- [wf-wps-kb](https://github.com/hayou2002/wf-wps-kb)：WPS 个人知识库写入与读取

## 许可与致谢

本项目采用 [MIT 许可](LICENSE)。内置 [Pathfinder](https://github.com/liliMozi/pathfinder) 由 liliMozi 创作，保留[原始许可](assets/pathfinder/LICENSE)与[来源、提交和文件摘要](assets/pathfinder.lock.json)。入口文件改名为 INDEX.md，正文和 64 份指南保持原样。工作流设计参考了 [Cursor pstack](https://github.com/cursor/plugins/tree/main/pstack)。
