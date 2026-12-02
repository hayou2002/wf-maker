# wf-maker

![wf-maker 工作流示意:五步做成工作流,脚本只回读结论](assets/readme/hero.svg)

把日常反复要走的流程,做成一个 `wf-` 开头的工作流 Skill,并负责它之后的更新、体检与脚本维护。

适合「同一件事每周都要走一遍、每次都要重新想一遍」的情况。它不替你做事,只负责把**流程、依赖、边界**组织清楚。

## 它会做什么

| 你说 | 它走 |
| --- | --- |
| 「帮我创建成一个工作流 skill」 | 脚手架五步:出大纲 → 停下等你确认 → 查参考库与相关技能 → 定融合方式 → 生成骨架并登记 |
| 「更新 / 检查某个工作流」 | 维护:报出依赖漂移和脚本过时,再按流程改 |
| 「这个技能能不能删 / 改名」 | 体检:反查它被哪些工作流引用,给出影响再动手 |

## 六条原则

1. **只登记引用,不抄正文。** 原技能更新后工作流照旧生效;真变了会报出来,由你决定改哪几条。
2. **大纲先给人看。** 先出大纲、停下等确认,再填细节。不替你把流程定死。
3. **先查库,再决定造不造。** 优先项目已有实现、官方能力和聚合入口;资料、Skill、服务与工具分开登记,不把链接当作已接通能力。
4. **确定的事交给脚本。** 重复、确定、可验证的步骤落进 `scripts/`,运行时只回读一行「结论 + 退出码」;旧了就按更新流程修,不靠人天天盯着。
5. **关键动作先问。** 新建和改工作流直接做;隐藏技能、删除、覆盖、改技能管理器勾选,先说影响再等确认。
6. **全局只留一行路由。** `wf.py route` 只写「场景 → 工作流路径」;细节留在工作流自己的 `SKILL.md`。

## 生成的工作流长这样

```text
wf-<名字>/
  SKILL.md                 触发描述 + 阶段顺序 + 习惯红线 + 停止点
  references/
    playbook.md            阶段细节,先大纲后填充
    habits.md              你的注意事项与踩坑,可持续增长
    environment.md         环境清单,由工具生成
    sops/                  可选:特定场景的细化 SOP
  scripts/                 确定、重复、可验证的步骤(输出一行「结论 + 退出码」)
  sources.json             机器读的依赖登记:来源、路径、哈希、用在哪一步
  vendor/<skill>/          没有可靠来源时才内置的快照
```

写作上守两条:给人看的,先讲人话,专业名词配解释;给 AI 看的规则句,一条一个动作、量化词写死、一处管一处。

参考库是可选的共享能力,不为每个工作流复制链接或强迫小任务联网。目录、状态、费用、许可和更新规则见 `references/reference-libraries.md`。

## 自带工具

`scripts/wf.py`,Python 3 标准库,不联网:

```bash
py -3 scripts/wf.py roots                 # 探测技能目录
py -3 scripts/wf.py scan --match "设计 图标"   # 按关键词粗筛本机技能
py -3 scripts/wf.py scan --match "视频 字幕" --deep # 连正文一起搜,找描述里没写的用法
py -3 scripts/wf.py new wf-xxx --title "标题"
py -3 scripts/wf.py new wf-xxx --with-sops   # 需要场景 SOP 时才加
py -3 scripts/wf.py build --spec assets/workflow-spec.example.json  # 按规格一次生成并自检
py -3 scripts/wf.py script new wf-xxx --name quick_check --purpose "检查什么"
py -3 scripts/wf.py script attach wf-xxx --skill kdocs --entry scripts/xxx.py --purpose "复用引用脚本"
py -3 scripts/wf.py link wf-xxx oil-plan --uses "阶段 2:定档"
py -3 scripts/wf.py link wf-xxx oil-delegate --config "委派给哪个 CLI" --config-where "~/.oil-dev/preferences.md"
py -3 scripts/wf.py bundle wf-xxx 自建技能 --uses "阶段 3"
py -3 scripts/wf.py bundle wf-xxx 有仓库但确需快照 --snapshot  # 例外,须显式确认
py -3 scripts/wf.py route --write <全局 AGENTS.md>   # 只写「场景 → 工作流」
py -3 scripts/wf.py check                 # 漂移检查 + 大纲缺项
py -3 scripts/wf.py check wf-xxx --strict  # 阶段缺判据/停点也算阻断
py -3 scripts/wf.py validate wf-xxx       # 结构静态校验
py -3 scripts/wf.py links oil-plan        # 反查:谁在用它
py -3 scripts/wf.py snapshot / bump       # 改前存档、改后升版本
py -3 -m unittest discover -s scripts -p "test_*.py"   # 回归测试
```

全部子命令都支持 `--json`。

## 规格生成

当阶段和判据已经想清楚时，不必再手写整套骨架。复制
[`assets/workflow-spec.example.json`](assets/workflow-spec.example.json)，
填好阶段、红线、依赖和额外文件，然后运行：

```bash
py -3 scripts/wf.py build --spec my-workflow.json
```

它会生成 `SKILL.md`、`playbook.md`、`habits.md`、`README.md`、`environment.md`
和额外文件，登记依赖，再自动跑 `check --strict` 和 `validate`。生成后只补领域内容，
不再重复搭骨架。

## 安装

```bash
npx skills add hayou2002/wf-maker
```

也可以直接把整个目录放进你的技能目录(如 `~/.agents/skills/`)。

## 依赖

本技能自身只依赖 Python 3。它引用 `oil-skill-creator`(建骨架、跑静态校验)和 `oil-plan`(先对话再落笔、定档)的做法,这两个技能可选:没装也能用,只是校验那一步要你自己跑。

## 同系列

- [wf-hana-app](https://github.com/hayou2002/wf-hana-app):Hana 扩展应用开发,从想法到上架
- [wf-github-ops](https://github.com/hayou2002/wf-github-ops):本地 Git 整理与 GitHub 上传
- [wf-design](https://github.com/hayou2002/wf-design):网页、界面、交互与视觉设计
- [wf-vibecode](https://github.com/hayou2002/wf-vibecode):日常 Vibe Coding
- [wf-dsh-plugin](https://github.com/hayou2002/wf-dsh-plugin):给 DeepSeek Harness 写插件
- [wf-hana-to-dsh](https://github.com/hayou2002/wf-hana-to-dsh):把 Hana App 移植成 DSH 插件
- [wf-study](https://github.com/hayou2002/wf-study):学习与备考,按页取料
- [wf-wps-kb](https://github.com/hayou2002/wf-wps-kb):WPS 个人知识库写入与读取

## 许可

MIT
