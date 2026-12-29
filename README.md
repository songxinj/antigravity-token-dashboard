<div align="center">

# Antigravity Token Dashboard

**零依赖、纯本地只读的 Antigravity（IDE / CLI）Token 用量与费用分析面板**

想知道你在 Antigravity 里烧了多少 Token、缓存省了多少钱、哪个项目和子代理最耗额度？<br>
30 秒一键启动，在本机解析记录、计算用量和估算费用。

简体中文 | [English](README_EN.md)

[![CI](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20External-2EA043.svg)
![Local First](https://img.shields.io/badge/Privacy-100%25%20Local%20%26%20Read--Only-7C3AED.svg)

[核心亮点](#核心亮点) · [界面预览](#界面预览) · [快速开始](#快速开始) · [隐私与安全](#隐私与安全) · [架构与 API 文档](docs/ARCHITECTURE.md)

<br>

![Antigravity Token Dashboard 概览预览](docs/screenshots/dashboard-overview.png)

<sub>* 界面截图由本地虚拟演示数据渲染生成，不含任何真实个人会话或工作区信息。</sub>

</div>

---

## 核心亮点

- **零外部依赖，开箱即用**：后端仅用 Python 3.9+ 标准库（`sqlite3`、`http.server`），前端为原生 HTML/CSS/SVG + 模块化 JS，无需 `pip install`、`npm install` 或任何构建步骤。
- **本地只读统计**：服务仅监听 `127.0.0.1`，只读解析本机 Antigravity 数据；用量分析无需联网，也无需安装 `agy` CLI。
- **精准计费与子代理归并**：直接解析原生 `.db` 中的 `gen_metadata` Protobuf 计费结构，完整覆盖常规轮次、上下文压缩与浏览器子代理，并自动将真实子代理归并到所属主会话（同时隔离人工 `@[Quote]` 对话）。
- **本地 SQLite 高速查询与增量同步**：本地服务基于 SQLite3 原地增量索引提供毫秒级按需聚合与真分页，支持定时自动同步、单次响应内联元数据与跨标签页状态广播。

---

## 界面预览

| 工作区排行 · 活跃热力图 · 输出速度与首字延迟 | 会话抽屉 · 子代理与上下文压缩追踪 |
| :---: | :---: |
| ![工作区排行、活跃热力图、输出速度与首字延迟](docs/screenshots/dashboard-analytics.png) | ![浅色主题会话详情抽屉](docs/screenshots/dashboard-drawer.png) |

<details>
<summary>展开查看完整页面长截图（浅色主题）</summary>
<br>

![Antigravity Token Dashboard 浅色主题完整界面预览](docs/screenshots/dashboard-light.png)

</details>

### 深色主题预览

| 深色主题 · 概览与费用分析 | 深色主题 · 会话抽屉 · 子代理与压缩追踪 |
| :---: | :---: |
| ![深色主题概览与费用分析](docs/screenshots/dashboard-dark-overview.png) | ![深色主题会话详情抽屉](docs/screenshots/dashboard-dark-drawer.png) |

---

## 核心功能

- **账户额度**：页头按模型组展示 5 小时和每周的剩余额度。点击额度栏可查看精确百分比和重置倒计时，按 `Esc` 收起。筛选时间、模型或工作区只影响用量统计。
- **用量与费用**：总 Token 同时显示简写和完整数值，窄屏自动换行。用量构成、趋势和费用构成统一用蓝色表示输入、紫色表示缓存读取、粉色表示输出。支持同期对比、USD / CNY 切换、缓存节省估算、自定义单价和在线参考价同步。
- **速度与响应延迟**：输出速度表示每秒生成的 Token 数，首 Token 延迟（TTFT）表示等到首个文本输出的时间。概览、明细表与会话抽屉均展示延迟中位数、P90 和有效样本数。悬停指标标题查看口径，悬停曲线查看分时数据，点击「输出速度」标题跳转到详细分析。
- **多维度可视化洞察**：每日/分时/累计趋势图、模型用量环形占比、工具调用分析（次数 / Token / 耗时 / 成功率）、工作区排行、星期 × 小时活跃热力图、输出速度与首字延迟趋势及分布。
- **会话下钻抽屉**：查看单个会话的当前上下文占用与压缩阈值（`ctx_limit`）、真实压缩次数与消耗、主会话与子代理 Token 占比、子代理明细下钻及逐请求速度/首字延迟/Token 走势。
- **流畅的日常使用体验**：浅色 / 深色双主题无缝切换，支持 `今天` / `24h` / `昨天` / `3天` / `7天` / `30天` / `90天` / `全部` / `自定义区间`，以及按模型族合并档位的分组筛选与工作区多选；筛选条件与抽屉状态自动写入 URL（刷新不丢失）；支持 `/` 搜索、`r` 增量同步、`[` / `]` 切换时间预设；底部提供「会话排行 / 模型汇总 / 工具汇总」三视图与一键复制会话 ID。

---

## 快速开始

### 环境要求

- **运行**：Python `3.9+`（纯标准库，无需安装任何第三方包）+ 任意现代浏览器
- **前端单测（可选）**：Node.js `18+`（仅使用内置 `node:test`）

### 30 秒一键启动（推荐）

```bash
git clone https://github.com/songxinj/antigravity-token-dashboard.git
cd antigravity-token-dashboard

# Windows（或直接双击 refresh.bat）
refresh.bat

# macOS / Linux
bash refresh.sh
```

脚本会自动检测本地服务状态：
- 若服务尚未运行：先增量采集 `~/.gemini/antigravity`（同时兼容 `antigravity-ide` 与 `antigravity-cli`），再启动 `http://127.0.0.1:8765` 并自动打开浏览器；
- 若服务已在运行：直接触发增量同步并刷新打开面板。

> 自定义端口可通过 `PORT` 环境变量指定，例如 Windows `set PORT=8766 && refresh.bat`，macOS / Linux `PORT=8766 bash refresh.sh`。

<details>
<summary>手动命令行 / 自定义数据目录</summary>

1. **手动增量采集或全量重建**：
   ```bash
   python collect.py
   python collect.py --full                # 忽略缓存全量重建
   python collect.py --root "C:\Users\<用户名>\.gemini\antigravity" --out "./data"
   ```
2. **手动启动本地服务**：
   ```bash
   python server.py --port 8765
   python server.py --port 8765 --no-browser
   ```

</details>

---

## 隐私与安全

- **源数据严格只读**：所有 Antigravity 原生数据库均以 SQLite 只读 URI（`?mode=ro`）打开，`transcript.jsonl` 与 Swarm 元数据仅作只读解析，绝不修改任何业务历史记录。
- **仅监听本机回环地址**：服务端严格绑定 `127.0.0.1`，并内置 `Host` / `Origin` / `Sec-Fetch-Site` 校验、`CSP`、`X-Frame-Options: DENY` 与静态路径白名单。
- **额度与价格查询**：打开面板时，后端可调用本机 `agy usage --json` 获取账户额度，CLI 可能使用当前登录状态联网；未安装 CLI 时仍可查看本地用量。手动同步价格或启用自动同步参考价时，后端会请求公开汇率与模型单价。
- **防误提交保护**：仓库 `.gitignore` 已默认忽略 `data/` 与 `*.sqlite`，请勿在分享或提交代码时打包个人 `data/` 目录。

---

## 架构、API 与开发测试

想了解 Protobuf 字段解析口径、子代理归并规则、SQLite 聚合查询、完整 HTTP API 清单与项目文件结构，请查阅 [**架构与技术文档 (docs/ARCHITECTURE.md)**](docs/ARCHITECTURE.md)。

全部单元测试同样零外部依赖（CI 在 Ubuntu、Windows 与 macOS 的 Python 3.9 / 3.11 矩阵上自动验证）：

```bash
# Python 语法检查与单元测试
python -B -c "import py_compile, pathlib; [py_compile.compile(str(f), doraise=True) for f in sorted(pathlib.Path('.').rglob('*.py')) if '__pycache__' not in f.parts]"
python -B -m unittest discover -s tests -v

# 前端语法检查与单元测试（需 Node.js 18+）
python -B -c "import subprocess, pathlib; [subprocess.run(['node', '--check', str(f)], check=True) for f in sorted(pathlib.Path('assets').rglob('*.js'))]"
node --test tests/test_frontend.mjs tests/test_frontend_ui.mjs
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。如果这个面板帮到了你，欢迎点个 **Star** 或提交 Issue / PR！
