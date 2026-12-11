# winscp-trans

WinSCP 各语言翻译包的 Scoop manifest。

在 GitHub 的 **Actions → Build WinSCP translation manifests → Run workflow** 中手动运行，`version` 留空时自动获取官网翻译页的最新版本，也可填写指定版本（例如 `6.7.2`）。Workflow 自动发现官网提供下载的所有语言，下载对应版本的 ZIP、校验内容并计算 SHA256，然后生成 `winscp-<语言代码>.json`。

运行成功后，在该次运行的 **Artifacts** 中下载 `winscp-translations-<版本>`，其中包含所有生成的 manifests，保留 30 天。`update_repo` 默认关闭，仅生成并上传 artifact；开启后将生成的 manifests 创建或更新到仓库根目录，有变化时自动提交到所选分支。缺少的语言会保留仓库中的原文件。更新模式需要仓库和分支规则允许 `GITHUB_TOKEN` 推送提交。

指定版本使用官网当前可下载语言列表；缺少翻译包（HTTP 404/410 或 ZIP 内缺少对应语言文件）时仅发出警告并跳过该语言，继续生成并上传其余 manifests。网络故障、ZIP 损坏或所有语言包均不可用时运行失败。

翻译 ZIP 缓存在 `.cache/winscp`，GitHub Actions 会跨运行恢复并保存缓存。每次运行仍请求官网翻译页，并对每个 ZIP 发送条件 GET：优先使用 ETag，否则使用 Last-Modified；仅在官网返回 304 时复用文件。同版本更新返回 200 时重新下载并计算哈希。官网未提供校验标识时每次完整下载；404/410 不缓存，缓存损坏时重新下载。

这种方式减少重复下载的数据量，保留每个语言包的更新检查请求，避免仅按版本或缓存时间复用造成漏更新。本地可用 `--cache-dir` 指定缓存目录。

推送或 PR 修改 `.github/`、`scripts/`、`pyproject.toml`、`uv.lock`、`.python-version` 或 `tests/` 时也会自动运行测试、生成最新版 manifests 并上传 artifact。Push 和 PR 触发不会更新仓库；仅变更生成的 manifests 时不会触发，避免重复请求官网。

本地运行：

```sh
uv sync --locked
uv run --frozen python -m scripts.update --output-dir /tmp/winscp-manifests        # 最新版
uv run --frozen python -m scripts.update 6.7.2 --output-dir /tmp/winscp-manifests  # 指定版本
uv run --frozen python -m unittest discover -s tests -v
```

依赖由 `pyproject.toml` 和 `uv.lock` 管理。Dependabot 每周检查 Python（pip/uv）和 GitHub Actions 依赖，更新 PR 通过上述 workflow 后自动 squash 合并；自动合并只处理本仓库 Dependabot 创建且测试提交与 PR 最新提交一致的 PR。

Manifest 使用 `suggest` 推荐 `extras/winscp`，不会自动安装依赖。使用翻译包前需安装 Scoop 的 `winscp`，并确保其版本与翻译包版本一致；全局安装翻译包时也需全局安装 WinSCP。语言文件写入 WinSCP 持久化的 `Translations` 目录，升级 WinSCP 时保留。卸载时仅删除内容仍与本包一致的语言文件，保留后来修改或替换的文件。
