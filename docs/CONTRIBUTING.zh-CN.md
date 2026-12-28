# 贡献指南

[English](CONTRIBUTING.md) | 简体中文

提交统计问题时，请用模拟记录说明客户端版本、输入字段、期望结果与实际结果。不要上传真实会话或个人报表。新增解析规则时，把正常请求、重复事件、缺失字段及 UTC 跨日边界写成回归测试。

## 开发与测试

```
token-meter     用户运行的命令
token_meter/    Python：报表、面板和维护命令
collector/      Rust：后台采集器和状态栏助手
tests/          Python 与浏览器测试
scripts/        打包脚本
docs/           文档、发行说明和截图
```

- 采集器位于 `collector/`，通过 `token-meter retention` 执行归档。Rust 使用 Cargo.lock 固定依赖。解析器只保存计算与归属所需的字段。更新数据结构时要兼容现有 SQLite 索引。
- `token_meter/` 中，`ledger.py` 生成面板数据，`pricing.py` 和 `subscriptions.py` 分别处理成本与订阅估算。更新价格时附上官方价格页、日期与长上下文分档测试。
- `web.py` 提供本机网页，`report.template.html` 同时用于在线和离线报告。用 `./token-meter demo` 生成模拟面板，在桌面和手机宽度检查筛选、窗口及金额。
- `i18n.py` 选择终端语言，并翻译已存储的文本。面板文案以英文书写，中文位于 `report.template.html` 的 `ZH` 表。修改时请同时更新两种语言。

在可写的项目根目录执行以下命令。测试用例自行生成模拟数据，不需要安装三家客户端。

```sh
make test
```

`make test` 构建两个 Rust 程序，顺序运行 Rust 和 Python 测试。只改 Python 时可执行 `make test-python`。若尚未构建，依赖二进制的集成测试会标为跳过。状态栏测试还需要 Bash。

浏览器测试使用 Node.js、Playwright 和 Chromium。安装测试依赖会联网。

```sh
npm install --no-save --package-lock=false playwright@1.66.1
npx playwright install chromium
make test-browser
```

## 资源测试

0.1.0 使用 Linux x86-64、Rust 1.101.0 和 Release 配置。资源基准读取 Linux 的 `/proc`，建议在负载稳定时单独运行。

```sh
cargo test --manifest-path collector/Cargo.toml --release --locked --test ingest budget -- --ignored --nocapture --test-threads=1
```

### 采集器

测试先创建 1,500 份 JSONL 文件和一个启用 WAL 的 SQLite 库，等待启动补采完成。静置 4 秒后，连续追加 20 批记录。每批约 64 KiB 非用量内容和 1 条用量记录，检测到入库后间隔 300 毫秒。每约 10 毫秒查询一次 SQLite。

本次空闲 RSS 为 4,124 KiB，CPU 计时无新增刻度，进程读取计数 `rchar` 无变化。采集时 RSS 采样峰值 4,132 KiB，平均占单核 0.103%，最长从写入至可查询为 190 毫秒。测试只测采集器。归档时另有短时 Python 进程，其内存、CPU、耗时与数据量有关。内存采样可能错过瞬时峰值，CPU 刻度为零表示低于此次测量分辨率。首次导入量和本机负载不同，实测值也会变化。

### 网页与磁盘

网页是独立的可选 Python 进程。一次 WSL2 测试中，用 10 万条单账号模拟用量记录、无额度快照的数据库启动网页。健康检查后 RSS 约 23.2 MiB，首次生成报表的进程峰值约 48.7 MiB，返回后约 45.4 MiB。未计入浏览器。采集器不依赖网页服务，关闭网页进程不会中断持续采集。

运行 `make build` 后用 `make size` 查看运行文件大小，用 `du -sh collector/target` 查看该次编译的磁盘占用。这里的 3.24 MiB 是两个程序、运行脚本和网页模板的文件长度合计。SQLite 主库、WAL、报告、依赖与工具链均单列。本次模拟数据库约 7.48 MiB，实际记录标识长度和快照数量会影响大小。

## 准备源码包

执行 `make dist`，查看 `dist/` 中的归档清单。只打包 `scripts/package_source.py` 显式列出的公开文件。新增源码或文档时同步更新清单。在空目录解压后运行 `make test` 和 `make demo`。检查 README 截图仅来自模拟数据。文档以英文为准，修改时同步更新对应的 `.zh-CN.md`。不要连同本地目录、构建产物、账号配置、数据库或报告一起分发。

提交前确认有权按项目的 Apache-2.0 许可证贡献相关内容。分发二进制前另行核对 [依赖声明](dependencies.md)。

## 制作 Release

在干净的 Linux x86-64 GNU 构建机上执行 `make release`。在运行前核对 Cargo.toml、Cargo.lock、两份 README 和 RELEASE.md 版本一致。构建要求 Rust 工具链带有 rust-docs 组件，以便打包标准库许可文件。编译环境决定可执行文件的 glibc 兼容范围，每个发布版本均需在目标环境实际测试。

- `collector/build-release.sh` 构建两个 Rust 程序，运行测试及基准，收集依赖许可并替换编译路径。用当前项目的 Cargo.lock 固定版本。
- `python3 scripts/package_release.py` 仅使用指定的编译输出和公开文件。分机构建时，可用 `--bundle 目录` 指向取回的 `collector/target/bundle`。不要压缩个人运行目录。
- `tests/test_release.py` 对最终压缩包进行解压测试，验证校验文件、空白 HOME、模拟日志、离线报表、网页启停、增量采集及覆盖升级。
- 仅将 `dist/release-版本号/` 内的两个压缩包与 `SHA256SUMS` 作为下载附件，`RELEASE.md` 用作发布正文。制作过程不会创建远端仓库、标签或发布记录。
