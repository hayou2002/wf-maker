# wf-maker

> 当前版本：`0.0.7`（2026-12-12）

![wf-maker 工作流示意：五步做成工作流，脚本只回读结论](assets/readme/hero.svg)

把日常反复要走的流程，做成一个 `wf-` 开头的工作流 Skill，并负责它之后的更新、体检、评测与退役。

它不替你做事，只负责把**流程、依赖、边界和证据**组织清楚。适合「同一件事每周都要走一遍、每次都要重新想一遍」的情况。

## 六条原则

1. **先跑真实任务，再固化。** 没跑通的流程先别写成 Skill；记录返工、判断标准和失败处理，再提炼阶段。
2. **只登记引用，不抄正文。** 原技能更新后工作流照旧生效；真变了由 `check` 报出来，用户决定改哪几条。
3. **大纲先给人看。** 先出阶段、产出和停点，停下等确认，再填依赖和细节。
4. **确定的事交给脚本。** 重复、确定、可验证的步骤落进 `scripts/`；脚本只回一行「结论 + 证据 + 退出码」。
5. **长期靠单源和证据。** 入口、playbook、habits 各有体量线；触发测试、盲测、真实任务证据写在固定位置，不靠「感觉不错」。
6. **关键动作先问。** 隐藏、删除、覆盖、改全局路由和发布，先说影响再动手；密钥值不进任何文件或对话。

## 生成的工作流

```text
wf-<名字>/
  SKILL.md                 触发描述 + 阶段顺序 + 红线 + 停止点
  references/
    playbook.md            默认：每阶段接手、步骤、交出、判据、停点
    evaluation.md          可选：触发、盲测、四层验证与评测证据
    stages/                可选：内容多时按阶段拆出细节
    habits.md              个人注意事项与踩坑
    constraints.md         用户强调与不可绕过的执行约束
    environment.md         环境清单，由工具生成
    sops/                  可选：特定场景的细化 SOP
  scripts/                 确定、重复、可验证的步骤
  evals/                   可选：trigger-queries.json 与 reviews/
  sources.json             机器读的依赖登记：来源、路径、哈希、用在哪一步
  vendor/<skill>/          没有可靠来源时才内置的快照
```

`SKILL.md` 给 Agent，`README.md` 给人；两边都写的只留一份主源，另一处链接。

## 第一次用

```bash
cd <wf-maker>
py -3 scripts/wf.py roots
py -3 scripts/wf.py route
```

运行只依赖 Python 3；`validate` / `snapshot` / `bump` 复用 `oil-skill-creator`，没装时只做创建与 `check`。

## 常用命令

```bash
py -3 scripts/wf.py new wf-xxx --title "标题"
py -3 scripts/wf.py build --spec assets/workflow-spec.example.json
py -3 scripts/wf.py link wf-xxx oil-plan --uses "阶段 2：定档"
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

全部子命令支持 `--json`；完整列表看 `py -3 scripts/wf.py --help`。

## 质量证据

结构全绿不等于好用。最少要有一份真实任务记录：

- `overlap` 看描述和兄弟工作流是否抢同一句话。
- `trigger` 生成 8–10 条正例和近邻负例；每条在新会话跑 3 次，正例命中低于 80% 或负例误触发高于 20% 就改描述。
- 完整档再做旧版/新版两个无历史子 Agent 的盲测，最多 1–2 轮；结论写进 `evals/reviews/YYYY-MM-DD-<task>.md`。
- 轻量工作流只做 L0 结构 + 触发测试 + 一个真实任务，不强制六维评分。

方法、评分表和证据模板见 `references/evaluation.md`。

## 维护与发布

- 每个维护批次只 `+0.0.1`，补丁号满 100 进位；只在收口升一次。
- 改前有 Git 用 Git，没有就 `snapshot`；改后 `check` + `validate`，恢复步骤也走同一套退路。
- 依赖首次 `--bootstrap`，之后按需 `--need`；分享前 `--portable` 必须没有来源缺口。
- 版本变化写 `references/changelog.md`；工作流自己的变化写 `sources.json` 的 `history`。

## 安装

```bash
npx skills add hayou2002/wf-maker
```

也可以把整个目录放进技能目录（如 `~/.agents/skills/`）。

## 同系列

- [wf-hana-app](https://github.com/hayou2002/wf-hana-app)：Hana 扩展应用开发
- [wf-github-ops](https://github.com/hayou2002/wf-github-ops)：本地 Git 整理与 GitHub 上传
- [wf-design](https://github.com/hayou2002/wf-design)：网页、界面、交互与视觉设计
- [wf-office](https://github.com/hayou2002/wf-office)：Word、PPT 与办公文档
- [wf-vibecode](https://github.com/hayou2002/wf-vibecode)：日常 Vibe Coding
- [wf-dsh-plugin](https://github.com/hayou2002/wf-dsh-plugin)：给 DeepSeek Harness 写插件
- [wf-dsh-to-hana](https://github.com/hayou2002/wf-dsh-to-hana)：把 DSH 插件移植成 Hana 扩展应用
- [wf-study](https://github.com/hayou2002/wf-study)：学习与备考
- [wf-wps-kb](https://github.com/hayou2002/wf-wps-kb)：WPS 个人知识库写入与读取

## 许可

MIT
