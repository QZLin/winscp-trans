# winscp-trans

WinSCP 各语言翻译包的 Scoop manifest。

在 GitHub 的 **Actions → Build WinSCP translation manifests → Run workflow** 中手动运行，`version` 留空时自动获取官网翻译页的最新版本，也可填写指定版本（例如 `6.7.2`）。Workflow 自动发现官网提供下载的所有语言，下载对应版本的 ZIP、校验内容并计算 SHA256，然后生成 `winscp-<语言代码>.json`。

运行成功后，在该次运行的 **Artifacts** 中下载 `winscp-translations-<版本>`，其中包含所有生成的 manifests，保留 30 天。Workflow 只生成并上传 artifact，不修改或提交仓库中的 manifests。

指定版本使用官网当前可下载语言列表；若该版本缺少任一翻译包，运行会失败，不会上传部分结果。

本地运行：

```sh
python -m pip install -r requirements.txt
python update.py --output-dir /tmp/winscp-manifests        # 最新版
python update.py 6.7.2 --output-dir /tmp/winscp-manifests  # 指定版本
```

使用翻译包前需安装 Scoop 的 `winscp`，并确保其版本与翻译包版本一致。
