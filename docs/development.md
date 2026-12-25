# 开发与发版

在 Windows x64 上安装 uv，在项目根目录运行以下命令。Python 版本见 [.python-version](../.python-version)，游戏窗口和任务列表见 [config.py](../config.py)。

```powershell
uv sync --locked
uv run --locked python -m unittest discover -s tests
```

## 日常维护

改任务时一并更新对应的 tests 和[使用指南](user-guide.md)。增减依赖用 `uv add` 或 `uv remove`，一起提交 pyproject.toml 和 uv.lock。项目配置、日志、截图和缓存保留在本地。提交前检查 `git diff --cached`。

## 调试游戏画面

在项目目录运行 `uv sync --locked` 安装依赖。手动启动游戏，保持窗口未最小化。在宿主机 PowerShell 中启动官方 MCP 服务。

```powershell
$env:OK_DISABLE_PYAPPIFY = "1"
uv run python -m ok mcp --config config:config
```

环境变量用于开发时关闭 PyAppify 更新检查和快捷方式创建。按 [官方 MCP 指南](https://github.com/ok-oldking/ok-script/blob/master/docs/mcp.md) 使用 `ok.core.mcp_server.discover_mcp_servers()` 获取当前项目的有效连接信息。仅限可信本地客户端访问，勿分享令牌。隔离终端无法访问本机回环地址时，在宿主机运行客户端。

直接调用 MCP 的 `screenshot`，检查返回的 `cached`、`captured_at` 和 `path`。首次初始化时如取帧失败，可稍后重试。截图保存在 `logs/mcp/observations/`。

## 试打包

[Windows 工作流](../.github/workflows/windows.yml) 在 PR 和 main 推送时运行单元测试。需要试包时，在 GitHub Actions → Windows → Run workflow 选择 main。成功后下载 windows 产物，解开外层压缩包即可看到安装程序、便携 ZIP 和 SHA256SUMS.txt。手动运行不会创建 Release。

构建机从 uv.lock 导出带哈希的 requirements.txt，在临时检出目录内补全 PyAppify 配置。以 main.py 为入口，使用 Python 3.12 和管理员权限。只维护根目录的 oitama.ico。构建时原样复制为 icons/icon.ico，并导出对应的 PNG，供启动器和安装程序使用。开发环境的 pyappify.yml 只配置名称和图标，避免改变本机快捷方式的启动参数。

在干净的 Windows 环境分别试装和解压。检查安装程序、ok-hbr.exe、快捷方式、主窗口和托盘图标，确认能在没有开发环境的机器上启动。先试「检查活动截止」，再检查计划任务和退出行为。不要在没有确认配置时直接跑消耗资源的任务。

## 正式发版

### 设置版本

在项目根目录运行 `uv version --short` 查看版本。如果已经是要发布的版本，直接跳到下一步。

用 `uv version 0.1.1` 指定版本，或用 `uv version --bump patch` 递增补丁号。两种方式选一种即可。uv 会同步更新 pyproject.toml 和 uv.lock，GUI 和打包脚本自动读取项目版本。改完后提交到 main 并检查测试结果。

```powershell
git add pyproject.toml uv.lock
git commit -m "准备发布 v$(uv version --short)"
git push origin main
```

### 推送标签，生成草稿

确认当前提交就是试包通过的版本，且 `git status --short` 没有输出。标签指向当前提交，不包含未提交的改动。

```powershell
$tag = "v$(uv version --short)"
git tag -a $tag -m "ok-hbr $tag"
git push origin $tag
```

最后一条命令只推送本次标签。若标签已经存在，先核对它指向的提交，不要覆盖。标签与项目版本不一致会中止构建。

在 [Actions](https://github.com/HSLix/ok-hbr/actions/workflows/windows.yml) 查看构建进度。成功后打开 [Releases](https://github.com/HSLix/ok-hbr/releases)，检查草稿附件和校验值，补充更新说明、配置迁移和已知问题。复测附件后点击 Publish release。已发布的标签保留原样，修复问题时递增补丁版本。

当前采用完整包更新，未配置在线增量更新或代码签名。升级前备份 configs。首次分发二进制包前，核对图标授权、[ok-script 条款](https://github.com/ok-oldking/ok-script#许可证)、Qt 界面组件以及随包依赖的许可和声明文件。
