# Token Meter

[English](README.md) | 简体中文

**看看你的 Claude Code、Codex 和 Antigravity CLI 把 Token 用在了哪里。**

同时用几个编程助手，或者来回切换账号时，很难说清这个月到底用了多少。Token Meter 读取这些工具本来就留在你电脑上的日志，把用量汇总到一个本机面板里。无需注册，用量数据也只留在你的电脑上。

![使用模拟数据的 Token Meter 面板，包含每日用量、订阅额度和账号明细](docs/images/demo.zh-CN.png)

你可以用它：

- 按自选日期范围对比不同账号和模型的用量
- 看看有多少输入来自缓存
- 了解同样的用量按公开 API 价格要花多少钱
- 查看最近记录的订阅额度和重置时间
- 在原始日志删除后，继续保留历史用量

面板支持中文和英文，默认跟随浏览器语言和系统外观。可以在页顶切换语言和深浅色模式。

## 开始使用

需要 x86-64 Linux 或 WSL2，glibc 2.39 或更高版本（例如 Ubuntu 24.04），以及 Python 3.11 或更高版本。不用安装任何 Python 包。

从 Releases 页面下载 `token-meter-0.1.2-linux-x86_64.tar.gz`，然后运行：

```sh
tar -xzf token-meter-0.1.2-linux-x86_64.tar.gz
cd token-meter-linux-x86_64
./token-meter
```

打开 <http://127.0.0.1:18731/> 就能看到用量。如果历史记录较多，第一次启动可能要稍等一会儿。按 Ctrl+C 停止。

只想先看看效果？运行 `./token-meter demo`，它会用虚构数据生成 `demo.html`，不会读取你的日志。

三个工具只用其中一个也没关系，Token Meter 找到什么就统计什么。

## 日常使用

| 命令 | 用途 |
| --- | --- |
| `./token-meter` | 采集用量，同时启动面板服务 |
| `./token-meter watch` | 只采集，不启动网页 |
| `./token-meter web` | 只启动面板 |
| `./token-meter report` | 保存离线报告 `report.html` |
| `./token-meter --port 18732` | 18731 端口被占用时换一个端口 |

采集器可以一直开着。日志没有变化时它不做事，内存占用约 4 MB。[我们是怎么测的](docs/CONTRIBUTING.zh-CN.md#资源测试)

详细记录保留 90 天，更早的会合并成每日总量，月度报告不受影响。

你还可以[给账号起名、添加其他日志目录](docs/usage.zh-CN.md#多账号设置)，或者[通过状态栏获取更新的 Claude 额度](docs/usage.zh-CN.md#claude-状态栏)。

## 你的数据

Token Meter 不上传任何内容，也不保存对话和登录令牌。它会读取本机的账号文件，以便在账号旁显示打码后的邮箱。唯一会联网的命令是 `./token-meter report --refresh-agy`，它通过官方 Antigravity CLI 查询当前额度。

面板只能从你自己的电脑访问，但没有密码，请不要把它暴露到公网。数据库和报告里有账号标识、使用习惯等个人信息，请不要放进问题反馈或公开仓库。[隐私说明](docs/SECURITY.zh-CN.md)

## 怎么看这些数字

- **Token** 根据本机日志统计。无法判断属于哪个账号的请求会列为「未归属」，仍计入总量。
- **API 成本** 用来比较，不是账单。它表示同样的用量按公开 API 价格要花多少钱。
- **订阅额度** 来自服务商，可能包含你在其他设备上的用量。
- **本机占比** 是估算值。点击可信度等级可以查看样本依据。

日期和月份按 UTC 计算。[完整的计算方法](docs/usage.zh-CN.md)

## 从源码构建

需要近期的稳定版 Rust 工具链、C 编译器、GNU Make 和 Python 3.11 或更高版本。

```sh
make build
./token-meter
```

改完代码后运行 `make test` 检查。其他内容见[贡献指南](docs/CONTRIBUTING.zh-CN.md)。

## 许可证

[Apache License 2.0](LICENSE)。Rust 依赖见[依赖清单](docs/dependencies.md)。Token Meter 是独立项目，与 Anthropic、OpenAI 和 Google 没有隶属关系。
