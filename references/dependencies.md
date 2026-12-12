# 依赖体检与来源完整性

依赖不是「我这里有」就够了。每个依赖都要能回答五个问题：

1. 是什么：技能名或系统工具名。
2. 从哪来：GitHub 仓库、技能页、插件或私有来源。
3. 什么版本：提交、tag 或最低版本。
4. 怎么装：安装命令或明确的手动入口。
5. 怎么验：`check` 命令或人工确认方法。

## 首次主动，后续按需

- **首次使用**：跑一次 `--bootstrap`。脚本全量检查，缺的会提醒；确认后安装，成功后把「已初始化」记到本机。
- **后续使用**：不主动全量扫描。某个步骤真正用到某个技能或系统工具，却发现没有时，跑 `--need 名字` 补装并复查。
- **安静原则**：首次齐全只回一行；之后状态为 ready 时默认静默。加 `--verbose` 才展开明细，`--quiet` 连首次成功也不输出。
- **不带参数**：`check_deps.py` 默认就是这套逻辑——没状态时全量，有状态且依赖清单没变时静默退出。

状态存在本机 `~/.config/wf-maker/state/`，不进工作流目录；换机器或依赖清单变化时会重新做首次探测。

## 命令

```bash
py -3 scripts/wf.py deps wf-xxx --bootstrap   # 首次：全量探测并记状态
py -3 scripts/wf.py deps wf-xxx --bootstrap --yes # 首次并自动补装
py -3 scripts/wf.py deps wf-xxx --need 技能名  # 后续：按需检查/补装
py -3 scripts/wf.py deps wf-xxx --portable    # 分享前：来源缺失也算失败
py -3 scripts/wf.py deps wf-xxx --emit        # 生成 scripts/check_deps.py
py -3 scripts/wf.py source wf-xxx 技能名 --repo owner/repo --subpath skills/技能名
```

- `deps` 默认只体检，不改文件。
- `--bootstrap` 首次会进入安装流程；默认逐项确认，非交互环境要显式加 `--yes`。
- `--fix` 单独用也可以补装；`--upgrade` 配合它升级可更新项。
- `--offline` 跳过 GitHub 最新版查询；`--no-run` 不执行 `system[].check`。
- `--force` 配合 `--bootstrap` 忽略已初始化状态，强制全量检查。

## 来源完整性

技能依赖至少有下面之一：

- `source.repo` + `source.subpath`：GitHub 上游。
- `source.url`：技能页、发布页或文档页。
- `source.install`：自定义安装命令。
- `source.private: true`：私有依赖，不随工作流分发。

只有 `source.root` + `source.rel` 的本机路径不算可复现。`deps --portable` 会把它算作「来源缺失」。

## 没有公开来源时内置

找不到 GitHub、技能页或安装命令时，不要把「私有」当成默认答案；能用就先内置：

```bash
py -3 scripts/wf.py bundle wf-xxx 技能名 --uses "用在哪一步"
```

内置会排除 `.env`、私钥和常见凭据文件，并把本机用户目录改写成 `~/`。仍需人工检查一遍：

- 示例文件里的真实 IP、主机名、账号、邮箱改成占位符。
- 真实密码、Token、私钥只放本机 `.env` 或 `~/.ssh/config`，不写进工作流。
- 内置副本改过之后更新 `bundle.digest`，再跑 `deps --portable`。

只有确实不能随工作流分发的内容才标 `--private`；能在仓库里带的，优先内置。

系统依赖只写「流程离开它就做不了」的专用件，例如 LibreOffice、FFmpeg、Windows-MCP、DSH、Hana。Git、Node.js、Python、浏览器、SSH 这类通用运行时不要登记；它们由项目环境或对应技能自己负责。专用件也要写全：

```json
{
  "name": "LibreOffice",
  "version": "24+",
  "url": "https://www.libreoffice.org/download/",
  "install": "winget install --id TheDocumentFoundation.LibreOffice -e",
  "check": "Test-Path \"$env:ProgramFiles\\LibreOffice\\program\\soffice.exe\""
}
```

`latest` 可选；没有时，`deps` 会尝试从 GitHub 发布页查最新版，查不到就显示「—」。

## 分享前检查

```bash
py -3 scripts/wf.py deps wf-xxx --portable
py -3 scripts/wf.py deps wf-xxx --emit
```

要求：没有「缺失」「版本不符」「来源缺失」。`new` / `build` 默认会生成 `scripts/check_deps.py`；旧工作流用 `--emit` 补。接收者第一次跑 `--bootstrap`，以后用到时跑 `--need`。

## 首次上手与凭据

- 缺依赖时，脚本只输出「缺什么、怎么装、装完跑哪条复查」，不要迫使 AI 去读脚本源码。
- 需要 API Key 时，不要求用户把明文贴进对话；用本机环境变量或系统凭据库，文档只写变量名和位置。
- 注册与配置步骤写进 README 或 `environment.md` 的「自定义配置」，不写进 `SKILL.md` 主体。
