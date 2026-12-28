# Token Meter · Linux 便携版

解压后在当前目录运行 `./token-meter`。看到本机地址后打开 [用量面板](http://127.0.0.1:18731/)。首次读取历史日志可能需要一些时间。按 Ctrl+C 同时结束网页与采集进程。

适用 x86-64 Linux 或 WSL2 的 Linux 环境。需要 glibc 2.39 或以上、libgcc_s、Python 3.11 或更高版本及其标准库 sqlite3。无需安装 Rust、Cargo、Node.js 或第三方 Python 包。当前没有原生 Windows、macOS、ARM 或 musl 发行包。

| 命令 | 功能 |
| --- | --- |
| `./token-meter --version` | 查看版本 |
| `./token-meter demo` | 用模拟数据生成 demo.html，无需登录 |
| `./token-meter --port 18732` | 更换网页端口，同时启动采集 |
| `./token-meter report` | 更新索引并写出离线 report.html |
| `./token-meter report --json` | 输出打码统计 JSON |
| `./token-meter watch` | 仅持续采集 |
| `./token-meter web` | 单独启动网页，适合已有采集器的用户 |
| `./token-meter statusline` | 接入 Claude 状态栏，加 `--remove` 移除 |
| `./token-meter retention` | 只读预览下次归档范围 |

面板顶部可以切换语言和深浅色模式。终端语言可用 `TOKEN_METER_LANG=zh` 或 `TOKEN_METER_LANG=en` 指定。

## 配置与隐私

在当前用户有写入和执行权限的私有目录内运行，WSL2 建议使用 Linux 家目录。程序以启动用户的 HOME 查找客户端。工作目录与启动脚本可以不在同一路径。数据库、配置和默认报表始终位于启动脚本所在的解压目录。

默认离线读取本机记录。只有明确使用 `./token-meter report --refresh-agy` 才会调用 agy 联网查询额度。不要公开数据库、个人配置、登录资料和实际报告。月报会包含所有月份的数据。网页仅绑定本机回环地址，无登录验证。

多账号设置和可选的 Claude 状态栏接入见 `docs/usage.zh-CN.md`。状态栏接入由使用者选择。持续采集默认保留 90 天明细，更早的用量按日汇总。

## 安装到用户目录

Token Meter 可以在你自己的任何目录里运行。想在任意位置使用 `token-meter` 命令，可以装到家目录并添加链接：

```sh
mkdir -p ~/.local/share/token-meter ~/.local/bin
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz -C ~/.local/share/token-meter --strip-components=1
ln -s ~/.local/share/token-meter/token-meter ~/.local/bin/token-meter
```

需要 `~/.local/bin` 在 `PATH` 中。数据库和报告保存在 `~/.local/share/token-meter`。

## 更新与卸载

1. 先退出当前程序，包括单独运行的采集器、网页和可能写入额度的客户端。备份整个旧目录或按 `docs/usage.zh-CN.md` 的备份说明保存 SQLite 数据。
2. 将新包解压到临时目录，核对版本和许可文件。把新包中 `token-meter-linux-x86_64/` 下的程序文件复制到旧目录，保留旧目录其他文件。不要运行带删除选项的目录同步命令。
3. 从 0.1.0 升级时，可以删除主目录里的 `.py` 文件、`report.template.html`、`SECURITY.md` 和 `SECURITY.zh-CN.md`，它们已移到 `token_meter/` 和 `docs/`。
4. 在原位置执行 `./token-meter --version` 和 `./token-meter`，检查历史统计。若曾接入 Claude 状态栏，迁移安装路径前先移除接入，迁移后重新接入。

卸载时先停止程序和移除可选的状态栏接入。解压目录同时保存个人数据，请先备份。项目许可证见 `LICENSE`，依赖许可见 `THIRD-PARTY-NOTICES.txt` 和压缩的 Rust 标准库版权文件。
