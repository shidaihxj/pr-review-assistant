# PR Review Assistant

这个项目为 GitHub PR 生成变更描述和初步审查建议，并用独立的安全门禁扫描新增行。AI 初审以普通评论发布。合并由目标分支的必过安全检查和人工审批规则控制。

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

| 配置 | 要求 |
|---|---|
| `AI_APPROVED_REPOSITORY` | 获准仓库的 `owner/repo`，与运行仓库完全匹配 |
| `AI_APPROVED_DATA_CLASS` | 获准外发源码时设置为 `approved-source` |
| `AI_ALLOWED_PATHS` | 空白分隔的文件或目录，例如 `src/ tests/example.py`。目录以 `/` 结尾。一次改动包含未获准路径时跳过整次调用 |
| `AI_APPROVED_ENDPOINT`、`MODEL_ENDPOINT` | 两者均设为同一个获准的完整 HTTPS 请求 URL |
| `MODEL_NAME`、`MODEL_API_KEY` | 模型名用变量；访问密钥存为 GitHub Actions Secret |

模型入口按代码中的 Chat Completions JSON 结构读写，单次请求的网络操作超时设置为 25 秒。普通读者可用样例模式和模拟测试了解流程，无需启用真实模型。

## 已验证范围与当前限制

- **安全门禁只覆盖两类规则。** 自动强阻断的范围是新增文本行里明确的私钥头和现有 GitHub 访问令牌格式。其他凭证类型、二进制、历史提交和逻辑漏洞未纳入这两条规则。其他风险由人工复核。
- **外发预检有覆盖边界。** 模型输入受路径允许列表、敏感文本规则和 48,000 字节上限约束。命中或解析失败时跳过整个请求。当前没有自动脱敏，模式匹配也无法识别所有敏感内容。
- **本地已有验证。** 样例门禁、真实 Git 生成的 diff 和合并候选校验已在本地执行。8 项单测使用模拟模型和 GitHub API，覆盖外发拒绝、请求内容、输出校验及发布行为。另行模拟了模型超时和 HTTP 503，失败任务无发布结果，另一项仍能生成，安全门禁结果保持独立。
- **远端待验证。** 目标仓库的可信必过绑定、fork PR、人工审批与实际合并阻断、真实 Actions 发布、模型服务兼容性均待端到端验证。合并队列尚未接入。正文写入前会检查版本和编辑冲突，GitHub API 的读写之间仍有并发窗口。
