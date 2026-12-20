# plugin-capability-registry · 插件能力注册表

## 1. 项目介绍

Agent 框架里"一切皆插件"：工具以插件形式声明能力，运行时按能力路由。本项目把这套机制抽象成独立可复用的注册表：插件声明 provides/requires/版本/优先级，注册表负责发现、校验（缺失依赖、循环依赖、能力冲突）、按能力选插件、执行前做输入契约门禁。

## 2. 核心架构

- **Capability**：能力声明（名称 + 输入字段契约 + 风险等级）。
- **Plugin**：插件清单（提供/依赖能力、版本、优先级、handler）。
- **CapabilityRegistry**：能力索引、按优先级+版本路由、拓扑排序、校验、调用门禁。
- **parse_version**：语义化版本比较（1.10.0 > 1.2.0）。

## 3. 目录结构

```
plugin-capability-registry/
  src/capability_registry.py       # 核心实现（331 行）
  tests/test_capability_registry.py# 21 项 unittest
  tests/make_screenshots.py        # 截图脚本
  screenshots/                     # 2 张真实截图
  README.md / .gitignore
```

## 4. 运行过程（真实实测）

```bash
python src/capability_registry.py
```

实测输出节选：

```
=== 插件能力注册表 · 真实运行 ===
[1] 已注册插件数: 4
[2] 能力索引: ['shell.exec', 'text.summarize', 'web.search']
[3] 能力路由:
    web.search -> search-http
    text.summarize -> summarizer
    shell.exec -> None
[4] 契约门禁拦截: 输入契约不满足，缺少字段: ['query']
[5] 拓扑加载顺序: ['search-cache', 'search-http', 'shell-exec', 'summarizer']
[6] 循环依赖检测: 已拦截: 检测到循环依赖，涉及插件 a
```

测试：`python -m unittest discover -s tests` → Ran 21 tests, OK。

## 5. 截图说明

- `01-demo-output.png`：能力路由、契约门禁、拓扑排序、循环依赖检测的完整输出。
- `02-unittest-result.png`：21 项测试结果。

## 6. 与参考项目的差距

参考项目：
- **deepseek-harness**（Everything is a Plugin）：https://github.com/deepseek-ai/deepseek-harness
- **HarnessRouter**（统一 agent harness 接口，UHP）：https://github.com/HarnessRouter/harnessrouter
- **AgenticX**（MCP Hub + 安全沙箱，GitHub Trending）：https://github.com/DemonDamon/AgenticX

差距：本项目是纯标准库教学级实现，handler 是内存函数、无真实进程隔离与 MCP 协议；不处理插件热加载/签名验证。胜在依赖拓扑与契约门禁逻辑透明、可单文件复现。

## 许可

MIT License.
