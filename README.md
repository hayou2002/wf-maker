# wf-maker

> 当前版本：`0.0.6`（2026-12-12）

![wf-maker 工作流示意:五步做成工作流,脚本只回读结论](assets/readme/hero.svg)

把日常反复要走的流程,做成一个 `wf-` 开头的工作流 Skill,并负责它之后的更新、体检与脚本维护。

适合「同一件事每周都要走一遍、每次都要重新想一遍」的情况。它不替你做事,只负责把**流程、依赖、边界**组织清楚。

## 它会做什么

| 你说 | 它走 |
| --- | --- |
| 「帮我创建成一个工作流 skill」 | 脚手架五步:出大纲 → 停下等你确认 → 查参考库与相关技能 → 定融合方式 → 生成骨架并登记 |
| 「看看现有工作流有没有跟上」 | 盘点:列出 schema、maker、审阅日期和提示,标出待刷新 / 待盖章 |
| 「更新 / 检查某个工作流」 | 维护:报出依赖漂移和脚本过时,再按流程改 |
| 「这个技能能不能删 / 改名」 | 体检:反查它被哪些工作流引用,给出影响再动手 |

## 十二条原则

1. **只登记引用,不抄正文。** 原技能更新后工作流照旧生效;真变了会报出来,由你决定改哪几条。
2. **大纲先给人看。** 先出大纲、停下等确认,再填细节。不替你把流程定死。
3. **先查库,再决定造不造。** 优先项目已有实现、官方能力和聚合入口;资料、Skill、服务与工具分开登记,不把链接当作已接通能力。
4. **确定的事交给脚本。** 重复、确定、可验证的步骤落进 `scripts/`,运行时只回读一行「结论 + 退出码」;旧了就按更新流程修,不靠人天天盯着。
5. **关键动作先问。** 新建和改工作流直接做;隐藏技能、删除、覆盖、改技能管理器勾选,先说影响再等确认。
6. **全局只留一行路由。** `wf.py route` 只写「场景 → 工作流路径」;细节留在工作流自己的 `SKILL.md`。
7. **长期可维护。** 入口、playbook、habits 各有体量线;超了先减、再拆。内容特别多时,playbook 收成阶段索引,细节进 `stages/` 或领域库。用 `audit` 看谁没刷新,审阅后 `stamp`;超过 90 天会提示深审,深审前跑 `usability` 做三场试用和无历史盲测,清单见 `references/governance.md`。
8. **强调要变成约束。** 同一件事被强调两次,就升级成停点或检查;只复述不算执行。
9. **加完回看体系。** 新增板块或文件后,检查定位、入口、顺序、重复和体量;只追加不算完成。
10. **文件有固定去处。** 项目文件按五区放,交付不混过程;清理只动可重建文件并留回收路径;日志与版本记录各归一处。
11. **先跑真实任务再固化。** 没跑通的流程先别写成 Skill;完整跑一遍,记录返工、判断标准与失败处理,再提炼阶段。
12. **验证分四层。** 结构检查、冷启动、真实任务、真实环境依次验证;只跑 `check` / `validate` 不算工作流好用。

## 生成的工作流长这样

```text
wf-<名字>/
  SKILL.md                 触发描述 + 阶段顺序 + 习惯红线 + 停止点
  references/
    playbook.md            默认:每阶段接手、步骤、交出、判据、停点
    stages/                可选:内容特别多时,按阶段拆出细节
    habits.md              你的注意事项与踩坑,可持续增长
    constraints.md         用户强调与不可绕过的执行约束
    environment.md         环境清单,由工具生成
    sops/                  可选:特定场景的细化 SOP
  scripts/                 确定、重复、可验证的步骤(输出一行「结论 + 退出码」)
  sources.json             机器读的依赖登记:来源、路径、哈希、用在哪一步
  vendor/<skill>/          没有可靠来源时才内置的快照
```

写作上守两条:给人看的,先讲人话,专业名词配解释;给 AI 看的规则句,一条一个动作、量化词写死、一处管一处。

## 文件治理

项目文件默认按五区:源文件 / `docs/` / `work/` / `outputs/` / `_temp/`;工作流目录只放技能文件。版本变化写 `CHANGELOG.md`,任务摘要写 `docs/开发日志.md`,关键取舍写 `docs/决策.md`。清理只动可重建文件,先列清单、进回收区、留 `manifest.jsonl`。细则见 `references/file-governance.md`。

参考库是可选的共享能力,不为每个工作流复制链接或强迫小任务联网。目录、状态、费用、许可和更新规则见 `references/reference-libraries.md`。

## 好用检测

结构全绿不等于好用。`wf.py usability wf-xxx` 给出自动信号和三场试用卡:冷启动、典型任务、维护任务;主观结果再用无历史子 Agent 做盲测，长文档用「文档消融」决定去留。六维评分和结论由真实任务证据填;总分低于 7 的,合并、重做或退役,不继续追加。细则见 `references/usability.md`。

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
py -3 scripts/wf.py link wf-xxx oil-plan --repo oil-oil/oil-dev-skills --subpath skills/oil-plan
py -3 scripts/wf.py link wf-xxx oil-delegate --config "委派给哪个 CLI" --config-where "~/.oil-dev/preferences.md"
py -3 scripts/wf.py source wf-xxx oil-plan --repo oil-oil/oil-dev-skills --subpath skills/oil-plan
py -3 scripts/wf.py bundle wf-xxx 自建技能 --uses "阶段 3"
py -3 scripts/wf.py bundle wf-xxx 有仓库但确需快照 --snapshot  # 例外,须显式确认
py -3 scripts/wf.py route --write <全局 AGENTS.md>   # 只写「场景 → 工作流」
py -3 scripts/wf.py check                 # 漂移检查 + 大纲缺项
py -3 scripts/wf.py check wf-xxx --strict  # 阶段缺判据/停点也算阻断
py -3 scripts/wf.py audit                 # 盘点全部工作流的 schema/maker/提示
py -3 scripts/wf.py audit wf-xxx --strict # 待刷新/待盖章也算失败
py -3 scripts/wf.py usability wf-xxx      # 好用检测:自动信号 + 三场试用卡
py -3 scripts/wf.py stamp wf-xxx --note "确认了什么"  # 审阅后盖章，不改工作流版本
py -3 scripts/wf.py validate wf-xxx       # 结构静态校验
py -3 scripts/wf.py deps wf-xxx --bootstrap # 首次使用：全量探测并记状态
py -3 scripts/wf.py deps wf-xxx --need 技能名 # 后续按需检查/补装
py -3 scripts/wf.py deps wf-xxx --portable # 分享前：来源缺失也算失败
py -3 scripts/wf.py deps wf-xxx --emit    # 生成可随工作流分发的 scripts/check_deps.py
py -3 scripts/wf.py links oil-plan        # 反查:谁在用它
py -3 scripts/wf.py env wf-xxx            # 重新生成环境清单
py -3 scripts/wf.py show wf-xxx           # 看依赖解析后的实际路径
py -3 scripts/wf.py config wf-xxx --needs "要定什么" --where "记在哪"
py -3 scripts/wf.py unlink wf-xxx 技能名    # 引用改回不依赖
py -3 scripts/wf.py unbundle wf-xxx 技能名  # 移除内置副本
py -3 scripts/wf.py hide 技能名 --agent codex  # 先打印，不执行
py -3 scripts/wf.py snapshot wf-xxx       # 改前存档
py -3 scripts/wf.py bump wf-xxx --reason "改了什么" --write  # 只在改工作流内容时；默认 +0.0.1
py -3 -m unittest discover -s scripts -p "test_*.py"   # 回归测试
```

全部子命令都支持 `--json`。

## 规格生成

当阶段和判据已经想清楚时，不必再手写整套骨架。复制
[`assets/workflow-spec.example.json`](assets/workflow-spec.example.json)，
填好阶段、`non_goals`（本期不做）、红线、依赖和额外文件，然后运行：

```bash
py -3 scripts/wf.py build --spec my-workflow.json
```

它会生成 `SKILL.md`、`playbook.md`、`habits.md`、`constraints.md`、`README.md`、`environment.md`、`scripts/check_deps.py`
和额外文件，登记依赖，再自动跑 `check --strict` 和 `validate`。生成后只补领域内容，
不再重复搭骨架。

## 安装

```bash
npx skills add hayou2002/wf-maker
```

也可以直接把整个目录放进你的技能目录(如 `~/.agents/skills/`)。

## 依赖

本技能自身只依赖 Python 3。它引用 `oil-skill-creator`(建骨架、跑静态校验)和 `oil-plan`(先对话再落笔、定档)的做法,这两个技能可选:没装也能用,只是校验那一步要你自己跑。

工作流依赖采用「首次主动、后续按需」：第一次用 `--bootstrap` 做全量探测，缺的提醒并安装；之后同一份依赖清单不重复扫，只有某一步真正用到依赖却发现没有时，才用 `--need 名字` 补装并复查。首次齐全只回一行，之后默认静默；`--quiet` 首次也静默。

系统依赖只登记流程专用件（如 LibreOffice、FFmpeg、Windows-MCP、DSH、Hana），不登记 Git、Node.js、Python、浏览器、SSH 等通用运行时，避免把环境清单做成通用开发环境。

找不到公开安装地址的技能优先用 `bundle` 内置；内置会排除凭据文件并改写本机路径，但真实 IP、主机名和账号仍需人工改成占位符，私人信息只留本机。

## 同系列

- [wf-hana-app](https://github.com/hayou2002/wf-hana-app):Hana 扩展应用开发,从想法到上架
- [wf-github-ops](https://github.com/hayou2002/wf-github-ops):本地 Git 整理与 GitHub 上传
- [wf-design](https://github.com/hayou2002/wf-design):网页、界面、交互与视觉设计
- [wf-office](https://github.com/hayou2002/wf-office):Word、PPT 与办公文档
- [wf-vibecode](https://github.com/hayou2002/wf-vibecode):日常 Vibe Coding
- [wf-dsh-plugin](https://github.com/hayou2002/wf-dsh-plugin):给 DeepSeek Harness 写插件
- [wf-dsh-to-hana](https://github.com/hayou2002/wf-dsh-to-hana):把 DSH 插件移植成 Hana 扩展应用
- [wf-study](https://github.com/hayou2002/wf-study):学习与备考,按页取料
- [wf-wps-kb](https://github.com/hayou2002/wf-wps-kb):WPS 个人知识库写入与读取

## 许可

MIT
