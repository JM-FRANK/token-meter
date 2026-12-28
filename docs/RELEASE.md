# Token Meter 0.1.2

See your Claude Code, Codex and Antigravity CLI usage on one local dashboard, in English or Chinese.

[中文说明](#中文说明)

## What's new in 0.1.2

- Choose today, yesterday, the last 7 or 30 days, this week, this year, all time or your own date range. Compare accounts, models, cache use and API costs across months. Dates use UTC.
- Switch between light and dark themes, or follow your system. The dashboard and offline reports remember your choice.
- See how much data supports the estimate of this computer's share. Click a confidence rating to see the sample count, token coverage and how much the rates vary.
- For limits reported in whole percentages, Token Meter groups consecutive increases to smooth out rounding. Monthly ratings give more weight to windows where this computer used more of the limit.

Upgrading from 0.1.1? Stop Token Meter, back up your folder and copy the new files into it. Keep your database and settings. Restart Token Meter and refresh the dashboard. Run `./token-meter report` to update an offline report. Estimates can change for recent windows. Archived estimates stay as they were.

## Which file do I need?

| File | Use it if |
| --- | --- |
| `token-meter-0.1.2-linux-x86_64.tar.gz` | you want to run Token Meter on Linux or WSL2 |
| `token-meter-0.1.2.tar.gz` | you want to build it yourself or contribute |
| `SHA256SUMS` | you want to check your download |

The ready-to-run version is about 1.8 MiB to download and 3.8 MiB unpacked. It needs x86-64, glibc 2.39 or newer, libgcc_s, and Python 3.11 or newer with `sqlite3`. There are no builds for native Windows, macOS, ARM or musl yet.

## Get started

Put the download and `SHA256SUMS` in the same folder. The first command should print OK.

```sh
grep '  token-meter-0.1.2-linux-x86_64.tar.gz$' SHA256SUMS | sha256sum -c -
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz
cd token-meter-linux-x86_64
./token-meter
```

Open <http://127.0.0.1:18731/>. Press Ctrl+C to stop. If the port is taken, try `./token-meter --port 18732`. To look around first, run `./token-meter demo` and open `demo.html`.

## What you can do

- Compare tokens, cache use and API-price costs by account, model and date range.
- Leave the collector running. It only reads logs when they change and used about 4 MiB of memory while idle in our test.
- See subscription limits and an estimate of how much this computer used. If there isn't enough data, the estimate is shown as unknown.
- Keep detailed records for 90 days, with daily totals, costs and finished limit windows kept for good.

Token Meter may not notice when you switch between accounts on the same plan. Your history is stored in the unpacked folder, so back it up before upgrading and never share that folder.

Licensed under Apache 2.0.

## 中文说明

支持在本机查看 Claude Code、Codex 和 Antigravity CLI 的用量。默认离线采集，支持多账号、模型筛选和 UTC 月报。

### 0.1.2 的变化

- 除了按月查看，还可以选今天、昨天、近 7 天、近 30 天、本周、今年、全部记录，或自定义起止日期。可以跨月比较账号、模型、缓存用量和等效 API 成本。日期按 UTC 计算。
- 在线面板和离线报告都支持深色和浅色模式。默认跟随系统，也会记住你的选择。
- 本机订阅占比旁会显示估算可信度。点击等级，就能查看有效样本数、覆盖了多少本机 Token，以及换算率的波动。
- 当官方额度只显示整数百分比时，合并连续上涨的区间，减少取整带来的波动。计算月度可信度时，本机估算用量越大的窗口权重越高。

从 0.1.1 升级时，先停止 Token Meter 并备份原目录，再把新版文件复制进去，保留数据库和配置。重启后刷新面板即可。离线报告请重新运行 `./token-meter report` 生成。近期窗口的估算值可能变化，已归档的估算保持不变。

### 选择下载

| 文件 | 适用场景 |
| --- | --- |
| `token-meter-0.1.2-linux-x86_64.tar.gz` | Linux / WSL2 直接解压运行，已包含两个 Rust 程序 |
| `token-meter-0.1.2.tar.gz` | 从源码构建或参与开发 |
| `SHA256SUMS` | 核对两个下载包的完整性 |

便携版下载约 1.8 MiB，解压约 3.8 MiB，统计数据库另计。需要 x86-64、glibc 2.39+、libgcc_s 和 Python 3.11+（含 sqlite3）。无需 Rust 工具链。WSL2 用户请在 Linux 终端执行。原生 Windows、macOS、ARM 和 musl 暂无预编译包。

### 开始使用

将便携版与 SHA256SUMS 放在同一目录，运行以下命令。校验应返回 OK。

```sh
grep '  token-meter-0.1.2-linux-x86_64.tar.gz$' SHA256SUMS | sha256sum -c -
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz
cd token-meter-linux-x86_64
./token-meter
```

打开 [本机面板](http://127.0.0.1:18731/)。按 Ctrl+C 停止。端口被占用时使用 `./token-meter --port 18732`。想先体验界面可以改用 `./token-meter demo` 并打开 demo.html。

### 本版功能

- 按账号、模型和日期范围汇总输入、缓存、输出和等效 API 成本。
- 文件有变化时增量入库。采集器短测空闲 RSS 约 4.0 MiB，网页和归档任务另计。
- 分开显示账号整体额度、本机占总额度和本机占已用额度。后两项为估算，样本不足时显示未知。
- 面板和终端支持中英文。
- 默认保留 90 天明细，长期保留每日汇总、成本和已结算的额度周期结果。

同套餐切号可能无法识别。已入库记录保存在解压目录的 SQLite 数据库中。升级前请备份，切勿将个人运行目录作为发行包分享。

项目使用 Apache-2.0 许可证。
