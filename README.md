# PR Review Assistant

这个项目为 GitHub PR 生成变更描述和初步审查建议，并用独立的安全门禁扫描新增行。AI 初审以普通评论发布。演示仓库的 `main` 已配置 `security-gate` 必过，人工审批阻断仍待验收。

## 本地运行

在项目根目录运行。需要 **Python 3.9 或更新版本**，无需安装 Python 依赖。以下示例使用仓库内的固定响应和合成 diff，无需模型密钥、GitHub 登录或网络请求。

```bash
# 生成示例 PR 描述和审查建议，结果打印到终端
python3 assistant.py describe examples/change.diff --mode sample
python3 assistant.py review examples/change.diff --mode sample

# 普通变更应通过，退出码为 0
python3 security_gate.py examples/change.diff

# 凭证样例应触发阻断，退出码为 1
python3 security_gate.py examples/credential.diff

# 运行模拟模型请求和发布测试
python3 -m unittest discover -s tests -v
```

凭证样例返回非零是预期结果。如果要查看退出码，在该命令后单独执行 `echo $?`。扫描遇到缺失文件或无效 diff 时返回 2。

检查自己的改动时，在 Git 工作区生成 unified diff，再把文件路径传给门禁。将基线替换为实际目标分支。下面的命令检查当前提交相对基线的改动，未提交的文件不在输入中。

```bash
git diff --no-color --no-ext-diff --no-textconv --no-renames \
  --no-relative --ignore-submodules=none --submodule=short \
  --src-prefix=a/ --dst-prefix=b/ origin/main...HEAD -- > /tmp/pr-review.diff
python3 security_gate.py /tmp/pr-review.diff
```

## CI 如何工作

| 工作流 | 职责 |
|---|---|
| [AI 助手](.github/workflows/assistant.yml) | 处理目标分支受保护的同仓 PR。按固定 base/head 生成 diff，分别生成描述和审查。发布作业更新正文中的 AI 区块和一条普通审查评论。单项生成失败时，另一项仍可发布。 |
| [安全门禁](.github/workflows/security.yml) | 从目标分支基线加载扫描器，核对合并候选的 SHA 和父提交，再扫描新增文本行。命中凭证、版本校验失败或扫描失败时，检查返回非零。 |

实际部署时，在 GitHub 规则集中绑定可信来源的必过安全工作流，保护工作流、扫描器与规则文件。AI 作业不加入必过检查。其他疑似安全问题交人工复核，确认后通过目标分支的必需审批要求修复。启用这些仓库设置后，应实测 GitHub 是否拒绝合并。

### 启用真实模型

模型外发默认关闭。团队确认仓库、外发数据范围和服务商政策后，再在 GitHub Actions 中配置以下变量和密钥。

这个公开演示仓库的正式助手使用 `pull_request_target`，该事件曾在作业启动前被 GitHub 的默认策略拦截。临时测试策略已清理，真实模型调用和 PR 发布尚未验收。本地样例和模拟测试不受该策略影响。

| 配置 | 要求 |
|---|---|
| `AI_APPROVED_REPOSITORY` | 获准仓库的 `owner/repo`，与运行仓库完全匹配 |
| `AI_APPROVED_DATA_CLASS` | 获准外发源码时设置为 `approved-source` |
| `AI_ALLOWED_PATHS` | 空白分隔的文件或目录，例如 `src/ tests/example.py`。目录以 `/` 结尾。一次改动包含未获准路径时跳过整次调用 |
| `AI_APPROVED_ENDPOINT`、`MODEL_ENDPOINT` | 两者均设为同一个获准的完整 HTTPS 请求 URL |
| `MODEL_NAME`、`MODEL_API_KEY` | 模型名用变量；访问密钥存为 GitHub Actions Secret |

模型入口按代码中的 Chat Completions JSON 结构读写，单次请求的网络操作超时设置为 25 秒。普通读者可用样例模式和模拟测试了解流程，无需启用真实模型。

### 在 GitHub runner 内模拟 AI 流程

[AI assistant simulation](.github/workflows/ai-simulation.yml) 仅在推送 `test/ai-runner-simulation` 分支时触发。工作流检出本次推送的提交，使用仓库中的合成 diff 和固定响应，在测试进程内模拟模型传输与 GitHub PR API。测试调用正式生成与发布入口，并覆盖外发预检、正常发布、超时、HTTP 503、两项失败和重复运行。它不需要模型端点、仓库变量或长期 Secret。工作流使用只读仓库权限拉取代码，测试结果留在 Actions 日志里。

在本地执行 `python3 -m unittest discover -s tests -v` 可运行同一套测试。模拟只验证脚本行为。真实 PR 发布、正式工作流的跨作业传递以及真实模型效果仍需单独验收。

## 当前限制与验证范围

- **安全门禁只覆盖两类规则。** 自动强阻断的范围是新增文本行里明确的私钥头和现有 GitHub 访问令牌格式。其他凭证类型、二进制、历史提交和逻辑漏洞未纳入这两条规则。其他风险由人工复核。
- **外发预检有覆盖边界。** 模型输入受路径允许列表、敏感文本规则和 48,000 字节上限约束。命中或解析失败时跳过整个请求。当前没有自动脱敏，模式匹配也无法识别所有敏感内容。
- **本地已有验证。** 样例门禁、真实 Git 生成的 diff 和合并候选校验已在本地执行。模拟测试覆盖外发拒绝、请求内容、输出校验及发布行为。模拟模型超时和 HTTP 503 时，失败任务无发布结果，另一项仍能生成，安全门禁结果保持独立。
- **GitHub 已验证。** [PR #1](https://github.com/shidaihxj/pr-review-assistant/pull/1) 的普通文本改动通过门禁。[PR #2](https://github.com/shidaihxj/pr-review-assistant/pull/2) 的合成私钥标记使必过检查失败，合并按钮被禁用。移除样本后，新提交通过检查，合并按钮恢复可用。两条测试 PR 均未执行合并。
- **远端待验证。** 正式 AI 工作流曾因公开仓库的 `pull_request_target` 策略在启动阶段失败。真实模型、PR 正文和评论发布、AI 故障时的合并表现均未验证。专用分支的 runner 模拟、fork PR、人工审批阻断及组织级可信工作流绑定也仍待验收。合并队列尚未接入。正文写入前会检查版本和编辑冲突，GitHub API 的读写之间仍有并发窗口。
