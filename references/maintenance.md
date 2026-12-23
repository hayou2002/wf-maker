# 维护流程

维护工作分六类：改工作流、评估内容、看漂移、换方式、隐藏、删除。前两类随时可做，后三类要先说清影响、等用户确认。

所有 `wf-` 工作流的更新默认走本文件的流程：Git 或 `snapshot` → 改 → `check` → `validate`。本地保留变更记录，获准上传时再升版复查。

## 目录

- 改工作流
- 回滚与恢复
- 先跑真实任务，再固化
- [更新内容与验证](evaluation.md)
- 生命周期与 maker 翻新：见 [lifecycle.md](lifecycle.md)
- 脚本过时了怎么改
- 看漂移
- 换融合方式
- 隐藏技能
- 删除与改名
- 环境清单
- 路径解析

## 先跑真实任务，再固化

工作流不是从空白文档想出来的。第一次创建前，先在不加载本工作流的情况下，把同一件真实任务完整跑一遍：

1. 记录实际步骤、等待点、返工点和用户中途纠正的地方。
2. 记下每次判断依据：什么算做完、什么情况必须停、哪些命令真的跑过。
3. 复盘时只保留稳定、重复、可验证的部分；一次性修补、个人偏好和未跑通的命令不写成规则。
4. 跑不通或只能靠现场发挥的部分标为 `TODO` 或写成「未验证」，不要编成完整流程。

已经有旧版工作流时，也先用旧版跑一次，确认问题出在流程、技能还是环境；不要凭印象重写。

## 更新内容与验证

先按 [evaluation.md](evaluation.md) 做内容质量、重叠、触发和 L0–L3 验证；确认要改，再回到「改工作流」。

## 改工作流

重要变更先按 [影响与回归](evaluation.md) 跑 impact。Maker 自身用 `wf.py check wf-maker --strict` 检查资料，另跑单测和 validate。它没有业务 sources.json。

更新内置 Pathfinder 时先备份 Maker，查上游许可和变更，在工作副本中从同一审核过的 Git 提交按原始字节整体替换 assets/pathfinder 下的 INDEX.md（上游 SKILL.md 只改文件名以免嵌套注册）、LICENSE 与 domains/，不混入旧文件。逐一比对 git show 原件，再重建同级 pathfinder.lock.json 的 source、commit、files（相对路径到 SHA-256）。复查索引和跨领域引用，运行自检和真实样例后再切换。独立安装的 Pathfinder 不会自动覆盖这份快照。

流程本身要动（加步骤、换技能、补判据）时，按这个顺序，不要直接上手改：

```bash
py -3 <wf-maker>/scripts/wf.py snapshot <工作流> --dry-run   # 先看快照计划
py -3 <wf-maker>/scripts/wf.py snapshot <工作流>             # 留一份旧版，放技能目录外的 workspace
```

- 快照放技能目录外，脚本拒绝覆盖已有快照；这样改坏了能对照，也能让另一个模型跑旧版做前后对比。
- 小改动可以直接改，但**每次动内容之前都值得留一份**——先看这个工作流有没有自己的 Git 仓库：有，Git 就是退路；没有，快照是唯一的恢复途径。
- 快照已存在时不要覆盖；用 Git 作为本次检查点，或换一个明确的快照批次名。

改完之后：

```bash
py -3 <wf-maker>/scripts/wf.py bump <工作流> --reason "改了什么" --write
py -3 <wf-maker>/scripts/wf.py check <工作流>
py -3 <wf-maker>/scripts/wf.py validate <工作流>              # 默认只验核心内容与安全问题
py -3 <wf-maker>/scripts/wf.py validate <工作流> --full        # 连内置副本和扩展资源一起检查
py -3 <wf-maker>/scripts/wf.py validate <工作流> --universal   # 全量检查并额外检查宿主耦合
```

默认每次升一个修订号（+0.0.1），同时把原因追加到 `sources.json` 的 `history`。不按功能大小跳 `minor` / `major`；老用法失效时在 `history` 写 breaking 说明，发布时用 tag / Release 讲清楚。改完必须复验，只改完不验等于没改完。默认验证基础结构、核心内容和安全问题，内置副本和扩展资源只记录提示，不把其内部问题升级成工作流阻断。宿主相关路径、局部 UI、参考资源和其他扩展能力由 Agent 按当前宿主复用、适配或跳过。需要审查扩展资源时显式运行 `validate <工作流> --full`，需要额外审查宿主耦合时运行 `validate <工作流> --universal`。

维护收口跑 `wf.py check <工作流> --sync`：只读核对来源、版本 / commit / 摘要证据、已装文件漂移、内置副本和派生环境清单是否同步；旧登记缺摘要会报缺证据，不会自动重写摘要。`bump --write` 发现环境清单与登记不同步会先拒绝写入；先跑 `wf.py env <工作流>` 再 bump，不自动信任新摘要。

同一次维护批次只 `bump` 一次。不要先手改 `metadata.version` 再跑 `bump`，否则会二次递增。

## 回滚与恢复

1. 先确认退路：有 Git 用 Git；没有就用 `snapshot` 输出的目录，不要猜路径。
2. Git：用 `git restore <文件>` 或 `git checkout -- <文件>`；不要 `reset --hard` 盖掉别人未提交的改动。
3. 快照：先把当前版本复制到工作区外留证，再把快照复制回工作流目录；不要直接在快照上改。
4. 恢复后跑 `check` + `validate`，确认依赖、版本、引用和阶段字段都回来了。
5. 在 `history` 或 `habits.md` 记「为什么回滚、恢复到哪个版本」；不要静默改回。

没有 `oil-skill-creator` 时，`snapshot` / `bump` / `validate` 可能跑不了；退回 Git 或手动复制整个工作流目录，完成后明确告诉用户哪一步没跑。

### 阶段变化同步清单

新增、删除或重排阶段时，一次改完这些位置，不要只改阶段表：

- `SKILL.md` 的阶段表与红线；
- `playbook.md` 的对应阶段；拆成索引模式时同步索引行；
- 索引模式下，`references/stages/` 文档的接手、交出、判据、命令与失败处理；
- `habits.md` 的新坑、`aftercare.md` 的收尾项、README 的阶段说明；
- 领域库文档：跨工作流经验放库，工作流只链接。

### 两类高频校验失败

- `reference-unreachable`：`references/` 下的文件只能从 playbook 到达，`validate` 仍算不可达。
  在 `SKILL.md` 的资源导航里补一条链接。
- `readability.long-paragraph`：Markdown 表格整块算一个段落。长表拆成两张，或删到 450 字以内；
  给列表项之间加空行不算修复。
- `运行时未加载`：文件已更新，但宿主仍用旧缓存。先强制刷新或重启，再判断改动是否有效；
  不要把「文件已改」当成「用户已经看到」。

## 脚本过时了怎么改

工作流里的脚本（`scripts/`）在运行时对不上预期时（多是退出码 `3（疑似过时）`，或结果明显不对），先按 [workflow-format.md](workflow-format.md)「脚本与检测器」的三类判：

- 世界真出问题 → 按工作流剧本处理，不动脚本；
- 环境缺件 → 补环境，不动脚本；
- 世界变形、旧假设失效（或检测标准太死）→ 才改脚本。

改脚本的步骤：

1. 留旧版：目录有 Git 就靠 Git；没有就先 `snapshot`。
2. 按世界的新形状改，只修过时，不顺手加功能、不扩大职权。
3. 在真实用例上重跑一次，通过才继续手头任务。
4. 把「为什么过时」记进 `habits.md`（比如「X 目录改名了」）。
5. 版本号不单升，攒到下次正常改工作流时一起 `bump`。

要动判据含义（放宽或收紧标准）或脚本有副作用时，先停下问用户。

## 看漂移

```bash
py -3 <wf-maker>/scripts/wf.py check            # 全部工作流
py -3 <wf-maker>/scripts/wf.py check wf-例子    # 单个
```

输出分三类，处理方式不同：

| 标记 | 含义 | 你该做什么 |
| --- | --- | --- |
| `[更新]` | 引用的技能内容变了 | 读一遍变更，问用户工作流里哪几条要跟着改 |
| `[注意]` | 内置副本和登记时不一致 | 确认是有意改的，还是有上游更新待同步 |
| `[问题]` | 登记的位置找不到了 | 阻断项。技能被删、被移走或根目录换了都会这样 |
| `[大纲]` | 还是 draft | 补内容、补清单，或跟用户确认先放着 |

漂移只报告，不自动改工作流。原技能改动常常和工作流无关，自动同步会把无关内容抄进工作流。

## 换融合方式

同一个技能可以换方式，命令会覆盖原登记：

```bash
py -3 <wf-maker>/scripts/wf.py link  <工作流> <技能>          # 改成引用
py -3 <wf-maker>/scripts/wf.py bundle <工作流> <技能>         # 改成内置，会写一份新副本
py -3 <wf-maker>/scripts/wf.py link  <工作流> <技能> --mode inline   # 改成不依赖
py -3 <wf-maker>/scripts/wf.py unbundle <工作流> <技能>       # 移除副本，改回不依赖
py -3 <wf-maker>/scripts/wf.py unlink <工作流> <技能>         # 引用改回不依赖
```

改完 `check` 会按新方式重新比对。内置改引用前先确认原技能还在，副本删掉就没了。

内置后先做隐私检查：确认副本没有 `.env`、真实 IP、主机名、账号、邮箱和私钥路径；示例文件改成占位符，真实凭据只留本机。改过副本后更新 `bundle.digest`，再跑 `deps --portable`。

## 隐藏技能

目的：让某个技能不再出现在某个宿主的技能列表里，但文件和工作流引用都还在。

先查引用关系：

```bash
py -3 <wf-maker>/scripts/wf.py links <技能>
```

没有工作流用它，才是隐藏的候选。有工作流在用也可以隐藏，工作流会按登记路径继续读到它。

```bash
py -3 <wf-maker>/scripts/wf.py hide <技能> --agent <宿主>          # 只打印命令
py -3 <wf-maker>/scripts/wf.py hide <技能> --agent <宿主> --apply  # 确认后执行
py -3 <wf-maker>/scripts/wf.py unhide <技能> --agent <宿主> --apply
```

- 不带 `--apply` 只打印将要执行的命令和影响，把命令给用户看过再执行。
- 执行后核对：宿主的技能目录里那个名字是否消失，技能本身的文件是否还在。
- 隐藏只对技能管理器管着的技能有效。本机自建、不在管理器里的技能，本工具不动它；要收起它只能移动目录，那属于删除操作。
- 恢复用 `unhide`，把宿主加回原来的勾选列表。

## 删除与改名

- **删工作流**：整个 `wf-<名字>` 目录就是工作流。按四步走，不要一句话带过：
  1. 先列影响：目录在哪、里面有哪些文件、有哪些技能是只服务它的、环境清单和引用记录会一起消失。
  2. 先查引用：`links` 看这些技能还被谁用着，被别的流程用的不能一起删。
  3. 等用户明确同意，再动手删。
  4. 删完确认目录不在了，并告诉用户哪些登记记录同时消失。
- **删技能**：先 `links <技能>`。有工作流引用就不删；确实要删，先把工作流里的登记一并处理干净。
- **改名**：不给技能改名。上游来源、目录名和技能名是绑定的，改名会让更新和同步对不上。给工作流改名可以，注意避开别的技能已经占用的名字。

以上三类都属于不可逆或有外部影响的操作：先说清影响，等用户明确同意再动手。

## 环境清单

```bash
py -3 <wf-maker>/scripts/wf.py env <工作流>                # 重新生成 references/environment.md
py -3 <wf-maker>/scripts/wf.py env <工作流> --install-plan # 附带可执行的恢复命令
py -3 <wf-maker>/scripts/wf.py deps <工作流> --bootstrap   # 首次使用：全量探测并记状态
py -3 <wf-maker>/scripts/wf.py deps <工作流> --bootstrap --yes # 首次并自动补装
py -3 <wf-maker>/scripts/wf.py deps <工作流> --need 技能名  # 后续按需检查/补装
py -3 <wf-maker>/scripts/wf.py deps <工作流> --portable    # 分享前：来源缺失也算失败
py -3 <wf-maker>/scripts/wf.py deps <工作流> --emit        # 生成 scripts/check_deps.py
py -3 <wf-maker>/scripts/wf.py source <工作流> <技能> --repo owner/repo --subpath 路径
```

清单里记录：每个依赖的来源、版本、安装方式、检查命令、是不是内置、需要哪些凭据（只写位置）。换机器时先跑 `deps --bootstrap`，缺的用 `--fix` 装回来，再用 `check` 核对版本。

首次使用主动全量探测；之后同一份依赖清单不重复扫。真正用到某个依赖却发现没有时，用 `--need 名字` 触发补装和复查。`deps` 是体检，不改文件；`--fix` 才会安装，默认逐项确认，非交互环境要显式加 `--yes`。首次齐全只回一行，之后默认静默；`--quiet` 首次也静默。分享前必须跑一次 `deps --portable`，确认没有「来源缺失」；确实不便分发的私有依赖标 `source.private: true`。

清单是生成物，不要手改。要改内容就改 `sources.json` 里的字段，或重跑 `link` / `bundle`，然后重新生成。维护时用 `check <工作流> --sync` 核对清单与登记/已装版本是否一致；不一致先重跑 `env`，不手改清单，也不自动改登记摘要。

## 路径解析

技能被隐藏后，工作流仍然可用，因为依赖按「根目录代号 + 相对路径」登记：

```bash
py -3 <wf-maker>/scripts/wf.py show <工作流>
```

输出每个依赖解析后的实际路径、关系、是否被隐藏、有没有失联。技能根目录代号由 `wf.py roots` 列出。
