# wf-maker 版本记录

版本体系统一从 `0.0.1` 起算；这里只记 maker 自身的实质改动。

## 0.0.1

- 新建与 `build --spec` 默认生成 `references/constraints.md`，并在 `SKILL.md` 增加「重点强调与约束」「文件治理」「维护与治理」三节。
- `build` 规格未写约束时使用两条通用约束（停点不可跳过、事实与证据），不再生成没有约束入口的工作流。
- `playbook.md` 拆到 `references/stages/` 后，`check` 与 `usability` 会合并统计阶段、判据与停点。
- 依赖哈希排除 `sources.json`、README、CHANGELOG、LICENSE、`.gitignore`：盖章只写元数据，不再让所有引用方误报「原技能已改动」。
- 补四条回归测试（脚手架契约三条、元数据不触发漂移一条），共 47 条全部通过。
