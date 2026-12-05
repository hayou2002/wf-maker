# wf-maker 版本记录

版本体系统一从 `0.0.1` 起算；这里只记 maker 自身的实质改动。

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
