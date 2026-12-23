# 公共环境配方与本地验证

## 安装和恢复

新建流程默认使用 `recipe: 1`。首次使用先读生成的 `references/environment.md`，再从工作流目录运行 `python scripts/check_deps.py --bootstrap --host 宿主名`。需要全部能力时加 `--full`。没有 Python 时，按配方人工检查并报告未验证项。只做只读检查时使用 `--status --json`。安装前确认目标范围，托管技能使用宿主正式入口。普通 GitHub 技能在用户确认后通过 Git、npx 和 skills CLI 全局复制安装。禁止把 `--yes` 作为默认值。工具、插件、固定版本和宿主权限按配方手动配置。`--no-run` 禁用自动安装。

Maker 目录中的等价入口是 `python scripts/wf.py deps 工作流目录 --status --host 宿主名 --json`。Windows 也可用 `py -3`。同一宿主始终传相同的标识或设置 `WF_HOST`。切换权限、角色或工具配置后，变更环境变量 `WF_HOST_REVISION`，使宿主与工具验证失效。没有宿主接口时，主动复验，不推测权限。

公共 `habits.md` 只写通用习惯。独立的私人模块只存偏好、角色映射和专项增量。换机用 `assets restore 私人目录 新目录 --latest` 获取最新候选，默认优先正式稳定发布，没有发布时获取默认分支。使用 `--cache 本地仓库父目录` 时取各仓库 HEAD。复验失败则去掉 `--latest`，用原锁定提交恢复到另一个新目录。存在指定补丁或树锁时先按锁恢复。候选不覆盖已安装内容。

## 四类职责与交接

按实际职责组织配方。无需新增等级或手填 layer，清单自动分组，空组省略。验证深度 L0 到 L3 另行评估。

| 职责 | 登记方式 | 何时使用 |
| --- | --- | --- |
| 核心专业能力 | core | 初始化准备，执行时看当前步骤，必要主路由同时列入 core_routes |
| 专项专业能力 | conditional | when 命中后必须具备，完整初始化一起检查 |
| 关联工作流 | provider_type 为 workflow | 按实际必要性另选三个等级之一，独立更新 |
| 可选增强 | optional | 缺失时用已有方法完成并说明限制 |

例如将下项放入 dependencies，增量登记用 `--handoff` 和 `--return-to`。

```json
{
  "name": "wf-example-team", "provider_type": "workflow", "install": "通过宿主安装协作工作流",
  "dependency": "conditional", "when": "需要独立审查",
  "handoff": "提交稳定产物、验收条件、只读边界和已有证据",
  "return_to": "验真阶段，带回问题位置、复现步骤与结论",
  "verify": "用已知反例确认独立审查能查出问题", "missing": "报告独立审查缺口"
}
```

主流程只交出明确子任务。沿用范围内授权和仍有效的成果，输入变化或需要独立视角时才重做。若同一任务已在调用链中，返回已有结论或报告缺口。执行新分支时在子流程检查对应 --need。父级状态检查沿用同一宿主的子流程核心验证记录，仍要验证交接本身。证据变化、缺失或仅完成配置时，相关路径不能判为已验证。

旧清单未注明等级时用 --status 查待分类项，逐项核实后再迁移。新建先用 build --dry-run 校验规格，正式 build 一次登记并生成清单，自动做离线来源、严格检查与规范校验。修改前后用原任务复测，勿重复运行无变化的步骤。

## 制作配方

在规格 `dependencies` 里声明依赖。主路由技能名同时写入顶层 `core_routes`。`link` 可用同名的连字符参数更新。`core` 是完整主线必需项，`conditional` 在 `--need 名称` 或 `--full` 时阻塞，`optional` 只报告缺口。`provider_type` 独立取 `skill`、`workflow`、`host`、`tool`、`builtin`。宿主能力通过 `provider` 声明提供者。配置和权限只写所需条件。下例是字段示意。

```json
{
  "core_routes": ["dispatch"],
  "dependencies": [{
    "name": "dispatch", "provider": "当前宿主", "provider_type": "host",
    "dependency": "core", "route_role": "任务交接", "uses": "分派只读任务",
    "config": "选择只读角色", "permissions": "只读",
    "verify": "给出一个临时文本，回收准确的行数和首行内容",
    "missing": "主线程继续，独立协作标为未验证"
  }]
}
```

外部技能写 `repo`、`subpath` 和 `version_policy: latest`。`pinned` 仅用于已知兼容限制，另填 `version` 与 `pin_reason`。外部工具在 `system` 登记。条件项要有 `when`，主线和分支都要有 `verify` 和 `missing`。校验公开来源用 `--portable`，它不证明运行能力。

## 记录证据

1. 查 `--status --json`，保存目标行的 `fingerprint`。未探测到的宿主能力显示未知。不要把存在的目录当作已配置。
2. 执行具体配置或最小任务，核对预期与实际结果。把脱敏的命令、结果与判据保存到工作流外的本地文件。宿主与工具由执行者确认，脚本只校验证据文件存在、非空且摘要未变。
3. 在同一宿主运行 `python scripts/check_deps.py --record dispatch --stage verified --fingerprint 验证前指纹 --evidence 证据文件 --host 宿主名`。可登记 `installed`、`configured`、`verified` 或 `failed`。工具可加 `--actual-version`。每项独立保留证据文件，失败时保留 `last_good`。记录后退出码反映整个所选范围，其他核心未完成时仍为 1。
4. 复查状态。退出码 0 表示当前检查范围通过，1 表示有阻塞，2 表示参数或执行错误。可选缺口单列。核心通过后仍要核对本次命中的条件项。

## 更新与迁移

`deps 工作流目录 --refresh` 只查上游，`--write` 只写本地观察记录。安装更新前先用 `impact 依赖名` 查引用者，核对来源、影响和可恢复副本。已授权时 `--fix --upgrade --need 名称` 更新目标，再查受影响工作流的 `--status`。验证指纹覆盖常见代码和配置文件、核心子依赖与证据文件。只复验失效项。状态按设备、宿主和目录保存在用户配置区的 `wf-maker/readiness` 下。最后成功版本和摘要用于定位回退目标，不含软件副本。找不到旧版本时明确报告。

旧工作流保留原命令行为。先在副本中整理旧字段，将 `host` 拆成提供方式与等级，移出私人项、安装观察与 `config_status`，再补 `recipe: 1`、路由、触发条件、验证与失败处理。用 `deps 工作流目录 --emit --portable` 重新生成独立检查器和环境清单，核对差异再实测。不要只改文档或手改生成物。
