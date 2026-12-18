# Antigravity Token Dashboard

简体中文 | [English](README_EN.md)

[![CI](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/songxinj/antigravity-token-dashboard/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20External-2EA043.svg)

离线优先的本地 Antigravity Token 用量分析面板，用于汇总并可视化 Antigravity（IDE / CLI）历史对话的 Token 消耗趋势、参考费用估算、输出速度分布、模型分布、工具调用分析、活跃时段热力图、工作区排行、上下文占用与压缩统计，以及单会话（含真实子代理自动归并）与模型汇总明细。

- **零外部依赖**：后端仅依赖 Python 3.9+ 标准库（`sqlite3`、`http.server` 等），前端为原生 HTML/CSS/SVG + 模块化 JavaScript，无需安装任何第三方包或构建工具。
- **只读与隐私安全**：严格只读解析本地 Antigravity 数据，服务仅绑定 `127.0.0.1`，不向任何外部服务器上传个人会话或用量数据。
- **在线按需查询 + 离线双模式**：本地服务基于 SQLite3 提供毫秒级按需聚合与真分页，也支持双击 `index.html` 通过 `file://` 纯离线查看。

## 界面预览

> 以下长截图由本地**虚拟演示数据**渲染生成，不含任何真实个人会话或工作区信息。

![Antigravity Token Dashboard 浅色主题完整界面预览](docs/screenshots/dashboard-light.png)

## 环境要求

- **运行**：Python `3.9+`（零第三方包依赖）+ 现代浏览器（Chrome / Edge / Firefox / Safari）
- **运行前端单测（可选）**：Node.js `18+`（仅使用内置 `node:test` 与 `node:assert`）

## 快速开始

### 方式一：一键刷新 / 启动（推荐）

- **Windows**：双击根目录下的 `refresh.bat`（纯 ASCII + CRLF，自动探测 `python` 或 `py -3`）
- **macOS / Linux**：在根目录执行 `bash refresh.sh`（纯 ASCII + LF，自动探测 `python3` 或 `python`）

脚本会严格校验 `http://127.0.0.1:8765/api/health` 的 `ok === true` 且 `app === "antigravity-token-dashboard"`：
- 若本地服务已运行，则自动触发 `POST /api/sync` 增量同步（遇 `409` 自动短暂重试）并打开面板；
- 若本地服务未运行，则先执行 `collect.py` 采集数据，再启动 `server.py` 并自动打开浏览器。

> 可通过环境变量 `PORT` 自定义端口，例如 Windows `set PORT=8766 && refresh.bat`，macOS / Linux `PORT=8766 bash refresh.sh`。

### 方式二：手动运行采集、本地服务或离线打开

1. **增量采集（支持零变更短路与纯 SQLite 轻量模式）或全量重建**：
   ```bash
   python collect.py
   python collect.py --no-offline
   python collect.py --full
   python collect.py --root "C:\Users\<用户名>\.gemini\antigravity" --out "./data"
   ```
2. **启动本地服务（默认端口 `8765`）**：
   ```bash
   python server.py --port 8765
   python server.py --port 8765 --no-browser --no-offline
   ```
3. **纯离线查看**：采集完成后，直接双击 `index.html` 即可通过 `file://` 加载 `data/data.js`，或在页面顶部导入 `data/data.json`。

## 只读安全与隐私声明

- **本地数据源严格只读**：
  - 对 `conversation_summaries.db` 与原生对话库 `conversations/*.db` 均使用 SQLite 只读 URI 模式（`?mode=ro`，遇到锁竞争自动退避重试；只读目录无活跃 `-wal` 时支持 `?mode=ro&immutable=1` 回退），绝不修改原数据库业务表或历史记录。
  - **SQLite WAL 模式说明**：当目标库处于 WAL（Write-Ahead Logging）模式时，SQLite 驱动在以 `?mode=ro` 协调共享读锁期间仍可能读写同目录的 `-shm` 共享内存锁索引；采集脚本本身不向源目录写入任何业务文件。
  - 对 `transcript.jsonl` 与 Swarm `members.json` 仅做只读解析，不创建、修改或删除源目录下的任何文件。
- **网络访问边界**：
  - 本地服务仅监听 `127.0.0.1`，所有统计与查询均在本地完成，**不会上传任何个人对话、路径或 Token 数据**。
  - 仅在用户主动点击同步（或开启“启动时自动联网同步参考价”）时，通过价格配置同步（`server_core/pricing.py`）向公开汇率接口与 OpenRouter 公开模型列表请求只读定价元数据（不附带任何本地数据或凭据）；默认离线启动，不自动外联。
- **开源分享提示**：仓库已通过 `.gitignore` 忽略 `data/` 与 `*.sqlite`，打包或提交前请确保不含个人 `data/` 目录。

## 数据来源与字段口径

默认数据根目录为 `~/.gemini/antigravity`（Windows 下通常为 `C:\Users\<用户名>\.gemini\antigravity`，可通过 `--root` 覆盖）：

- **主数据源（原生对话数据库）**：单趟 `os.scandir()` 扫描 `<root>/conversations/*.db`（默认根目录同时汇总 `antigravity-ide` 与 `antigravity-cli`，并收集 `.db-wal` 统计属性；同一 `conversation_id` 跨目录并存时按有效文件大小、更新时间与目录优先级自动择优，首选库为空或不可读时自动尝试兄弟库）：
  - **计费字段与上下文阈值（`gen_metadata`）**：采用单遍按需过滤 Protobuf 解析器读取计费子结构 `u = w[4]`，其中 `u[2]` 为纯未缓存输入 `input_tokens`、`u[3]` 为 `output_tokens`（含思考 Token）、`u[5]` 为 `cache_read_tokens`，`u[1]` 为 `ModelOrAlias` 模型枚举号（仅用于模型映射，绝不计入输入 Token），自动过滤三项全为 `0` 的空步；同步解析 `w[9][10][4]` 记录每会话最新的有效上下文压缩阈值 `ctx_limit`。
  - **严格优先级模型规范化**：按 **权威枚举号 `MODEL_ENUM_MAP[u[1]]` → 精确执行/日志模型 ID `MODEL_ID_MAP[w[19]]` → 模型族 + 词边界档位正则（`XHigh` 优先于 `High`）** 规范化模型名，防止父会话 UI 标签 `w[21]` 覆盖实际执行模型。
  - **全步骤计费覆盖（`step_type IN (14, 15, 23, 85)`）**：
    - `step_type = 14`：统计用户消息数 `user_msgs`。
    - `step_type = 15`：常规规划响应时间戳关联与兜底链，标记 `kind = 0`。
    - `step_type = 23`（**原生 DB 上下文压缩直接计费**）：支持 `status ∈ {3, 5, 6}`，保留 `steps.metadata[9]` 中的真实计费模型与 Token，排除早期 `< 1000` Token 的纯标题初始化检查点，标记 `kind = 1`；并与 `transcript.jsonl` `CHECKPOINT` 按 `step_index` 去重互补。
    - `step_type = 85`（**浏览器子代理 `browser_subagent` 计费**）：覆盖携带非零 `steps.metadata[9]` Token 的调用，严格按 `u[1]` 映射模型，标记 `kind = 2`（不计入主会话上下文水位，不计入速度样本）。
  - **8 元组记录格式与同秒保序**：每条输出记录采用 `[ts_epoch_sec, convIdx, modelIdx, input, cache_read, output, dur_s, kind]`（`kind`: `0 = 常规`, `1 = 上下文压缩`, `2 = 浏览器子代理`），同秒多步按会话内提取序号 `seq` 严格保序。
- **空库日志回退与分段去重**：若原生 `.db` 无有效记录，自动回退读取同源 `transcript.jsonl`，支持 `step_index` 回退分段去重；缺失模型字段的早期日志归类为 `"未记录模型 (旧日志)"`。
- **跨目录会话标题恢复、Swarm 标题与精准子代理判定**：
  - 默认根目录下合并读取 `antigravity`、`antigravity-ide`、`antigravity-cli` 的 `conversation_summaries.db` 及 `brain/*/.system_generated/swarm/members.json`，并清洗 `<USER_REQUEST>` 包装标签。
  - **仅对真实子代理（`is_true_subagent`: `agent` 非空或 `user_msgs == 0`）执行父链工作区继承与父子归并**；人类通过 `@[Quote]` 创建的独立对话保留自身真实工作区，杜绝工作区污染与误归并。
- **版本化增量缓存、SQLite3 聚合索引库与零变更短路**：
  - 增量缓存 `data/.collect_cache.json` 记录各会话指纹及元数据/输出摘要；采集产物 `data/data.json`、`data/data.js` 与 `data/dashboard.sqlite` 全部准备完成后原子发布，发布中途失败自动回滚。
  - 元数据、源文件与现有输出均未变化时返回 `unchanged: true`，零变更短路复用已有快照。

## 指标与页面功能

- **总 Token 与双行数值同屏**：`total = input + cache_read + output`；全站采用 **上方简写（K/M/B/T）+ 下方小号精确千分位** 双行展示（悬浮 Tooltip 同时提供精确值与简写）。
- **参考费用估算与自定义/实时单价（`#costStrip` / `#pricingModal`）**：支持 `USD` / `CNY` 切换、按模型家族自定义单价（在线模式持久化至 `data/settings.json`，离线回退 `localStorage`）、单行还原与一键恢复默认、缓存节省展示及按需在线同步公开汇率与参考价（默认不静默联网）。*注：底层 `.db` 未单独落盘 `cache_creation_input_tokens`，费用估算不含显式缓存写入溢价及长上下文阶梯倍率，仅供参考。*
- **KPI 环比徽标（PoP Delta）**：中文红涨绿跌配色；`今天` 及以今天结尾的多日预设自动对齐同期等长日内进度；历史不足两倍跨度时自动隐藏不完整对比。
- **灵活筛选、URL 状态保留与快捷操作**：支持 `今天`、滚动 `24h`、`昨天`、`3天`、`7天`、`30天`、`90天`、`全部` 与自定义区间，支持模型与工作区搜索多选、分时/累计趋势切换、独立范围/指标切换的活跃热力图；筛选条件、当前页签与打开的会话抽屉自动同步到 URL 参数（刷新保留视图），并提供 `/` 聚焦搜索、`r` 增量同步、`[`/`]` 切换时间预设快捷键；底部支持 **「会话排行 | 模型汇总 | 工具汇总」** 三视图分析与防公式注入的 UTF-8 BOM CSV 导出。
- **子代理归并、上下文占用与下钻抽屉**：主会话排行自动合并真实子代理；抽屉展示当前上下文占用 / `ctx_limit` 占比、峰值、`刚完成压缩` 提示、真实压缩次数与消耗、主会话/子代理占比、工具调用明细、子代理下钻与逐请求 Token/速度图表。
- **输出速度口径**：原生 `gen_metadata` 取 `first_text_seconds + stream_seconds`（中断/错误、压缩与浏览器子代理不计入速度样本）；长序列分桶速度按加权均值 `Σout / Σdur` 计算。

## 本地服务 API 与安全策略

`server.py` 基于 Python 标准库 `BaseHTTPRequestHandler` + `ThreadingHTTPServer`，仅监听 `127.0.0.1`：

- `GET /api/health`：健康检查（返回 `{"ok": true, "app": "antigravity-token-dashboard"}`）
- `GET /api/meta`：返回数据集元信息、`data_version`、全局模型、工具与工作区列表
- `GET /api/overview`：按时间范围、时区（支持 DST IANA `tz` 与 `tz_offset`）、模型与工作区聚合 KPI、PoP 环比、趋势、热力图、速度与工具调用汇总
- `GET /api/conversations`：SQLite 真服务端分页（`LIMIT/OFFSET`）、全列排序与跨主会话/子代理搜索
- `GET /api/conversations/<conv_id>`：抽屉懒加载（`rollup=1` 主会话归并 / `rollup=0` 子代理下钻）
- `GET /api/export/conversations.csv`：带 UTF-8 BOM 与 CSV 公式注入防护的筛选导出
- `GET /api/data`：完整原始 JSON 兼容接口
- `POST /api/sync`：增量同步（`?full=1` 或 `{"full": true}` 全量冷扫重建；`?offline=0` 仅更新 `dashboard.sqlite`，后台自动同步默认启用）
- `POST /api/pricing/sync`：在线同步公开 USD/CNY 汇率与参考模型定价
- `GET/POST /api/settings`：读写本地持久化的价格与偏好配置（`data/settings.json`）
- `GET /assets/bundle.css` / `/assets/bundle.js`：零构建内存拼包静态资源（按文件 mtime 自动失效，访问 `/?raw=1` 可切回逐文件调试）

安全与性能边界：Windows 启用 `SO_EXCLUSIVEADDRUSE` 防端口双开；严格校验本地 `Host`、`Sec-Fetch-Site`、`Origin`、`64KB` 请求体上限、`10s` 超时与脱敏 `500` 响应，全站下发 `CSP`、`X-Frame-Options: DENY` 与 `Referrer-Policy: no-referrer`；静态资源采用白名单校验禁止越界访问；内置 `gzip`、强 `ETag`/`304`、有界 API LRU 缓存及 `collector/*.py` 原子热重载。

## 运行测试与检查

项目全部测试同样零外部依赖（CI 会在 Ubuntu 与 Windows 上自动执行）：

```bash
# Python 语法检查与单元测试
python -m py_compile collect.py server.py server_core/*.py collector/*.py tests/*.py
python -m unittest discover -s tests -v

# 前端语法检查与单元测试（需 Node.js 18+）
for f in assets/*.js assets/charts/*.js assets/app/*.js; do node --check "$f" || exit 1; done
node --test tests/test_frontend.mjs tests/test_frontend_ui.mjs
```

> Windows PowerShell 5.1 不自动展开通配符，可改用循环或直接参考 `.github/workflows/ci.yml` 中的跨平台脚本。

## 文件结构

```text
antigravity-token-dashboard/
├── .github/workflows/ci.yml        # GitHub Actions 跨平台 CI（Ubuntu + Windows）
├── .gitattributes                  # 跨平台换行符规范（.bat=CRLF，.sh 与源码=LF）
├── .gitignore                      # 忽略本地 data/ 个人数据、SQLite 与缓存文件
├── LICENSE                         # MIT 开源协议
├── README.md                       # 中文项目文档
├── README_EN.md                    # 英文项目文档
├── docs/screenshots/               # README 演示截图（基于虚拟数据渲染，无隐私泄露）
├── refresh.bat                     # Windows 一键探测在线刷新或采集启动脚本
├── refresh.sh                      # macOS / Linux 一键探测在线刷新或采集启动脚本
├── collect.py                      # 采集 CLI 入口与向后兼容公共门面（委托 collector/）
├── collector/                      # 模块化只读采集与 SQLite 查询包（纯标准库）
│   ├── __init__.py                 # 公共符号统一导出
│   ├── models.py                   # 常量、NamedTuple、MODEL_ENUM_MAP 与模型规范化
│   ├── proto.py                    # 单遍有符号 int64 安全 Protobuf 线协议解析器
│   ├── metadata.py                 # 工作区 URI、summaries 读取、标题清洗与 is_true_subagent
│   ├── discovery.py                # 单趟 os.scandir 探测（DB / -wal / transcript / Swarm）
│   ├── native_db.py                # 原生对话 SQLite 只读采集（step 14/15/23/85）
│   ├── native_db_decode.py         # gen_metadata Protobuf 解码、时间戳对齐与压缩去重
│   ├── transcript_scan.py          # 二进制 CHECKPOINT 快速扫描与首条 USER_INPUT 提取
│   ├── transcript.py               # 流式回退分段安全 transcript.jsonl 采集器
│   ├── sources.py                  # 单会话提取编排与公共门面
│   ├── sqlite_utils.py             # 只读 SQLite 重试、fsync 与跨进程文件锁
│   ├── cache.py                    # 版本化增量缓存与零变更短路
│   ├── db.py                       # dashboard.sqlite（schema v3）原子构建与元数据读取
│   ├── db_aggregate.py             # 会话树、上下文统计与工作区预聚合
│   ├── outputs.py                  # 摘要统计、原子 JSON/JS 写出与 CLI 汇总打印
│   ├── pipeline.py                 # 8 元组组装、子代理归并与 run_collect 编排
│   ├── query.py                    # SQLite3 只读查询引擎公共门面
│   ├── query_time.py               # DST 安全 IANA 时区历法算术与 PoP 边界计算
│   ├── query_common.py             # 查询参数校验、缓存键规范化与 SQL WHERE 构建
│   ├── query_meta.py               # /api/meta 元数据与上期 PoP 单趟查询
│   ├── query_overview.py           # /api/overview 单趟下推聚合（KPI/PoP/工作区）
│   ├── query_summaries.py          # 模型汇总、热力图洞察与速度分位数构建
│   ├── query_timelines.py          # 分时/24h/按日/按周趋势与迷你趋势线构建
│   ├── query_tools.py              # 工具调用统计 SQLite 查询
│   ├── query_conversations.py      # /api/conversations 真分页与 CSV 防护导出
│   └── query_detail.py             # 单会话详情抽屉懒加载与子代理归并查询
├── server.py                       # 本地 HTTP/1.1 CLI 启动入口（薄门面，委托 server_core/）
├── server_core/                    # 本地服务端核心子模块（纯标准库，低耦合高内聚）
│   ├── __init__.py                 # 包初始化
│   ├── http_base.py                # SecureHttpHandler：HTTP/1.1 传输、安全头与缓存响应原语
│   ├── handler.py                  # DashboardHTTPServer 与 DashboardHandler 路由分发
│   ├── runtime.py                  # CollectRuntime：热重载状态、并发锁与依赖注入容器
│   ├── api.py                      # SQLite 查询执行与 /api/sync 参数/响应封装
│   ├── bundle.py                   # 零构建内存 CSS/JS 拼包与模板实时组装
│   ├── html_assembler.py           # 声明式 HTML 片段组装器（templates/ -> index.html）
│   ├── cache.py                    # 静态文件缓存、DB 版本缓存与有界 API LRU 缓存
│   ├── pricing.py                  # 公开 USD/CNY 汇率与参考单价同步（复用前端目录）
│   ├── reload.py                   # 读写锁与 collector/*.py 隔离原子热重载
│   ├── settings.py                 # data/settings.json 本地配置校验与原子持久化
│   └── support.py                  # HTTP 内容协商、ETag 与静态白名单解析
├── templates/                      # 模块化 HTML 源码（按业务区块高内聚拆分）
│   ├── shell.html                  # 主页面壳、样式/脚本清单与 @include 插槽
│   └── partials/                   # 独立区块片段（topbar/empty-state/kpi-cost/trend-models/tools/workspace-heatmap/speed/tables/drawer/modals-nav）
├── index.html                      # 由 templates/ 组装生成的离线就绪页面（支持直接 file:// 打开）
├── assets/
│   ├── theme-init.js               # 首屏无闪烁同步主题初始化脚本（零内联脚本）
│   ├── style.css                   # 基础样式层（与 assets/styles/*.css 由 index.html 组合加载）
│   ├── styles/                     # 模块化双主题样式表（tokens/layout/charts/drawer/tools 等）
│   ├── charts.js                   # SVG 图表核心引擎（调色板、双行格式、比例尺与分桶）
│   ├── charts/                     # 模块化图表组件（axes/bar-line/cartesian/categorical/donut-legend/hbar/heatmap/hover/line/sparkline/tooltip）
│   ├── app.js                      # 前端引导入口与事件绑定
│   └── app/                        # 模块化前端引擎（api-client/data-engine/filters/pricing/render-*/sync/tools 等）
├── tests/
│   ├── test_collect.py             # 采集器、Protobuf、step 23/85、回退分段与增量缓存单测
│   ├── test_db_api.py              # SQLite 构建、聚合口径、分页/搜索/抽屉/工具/CSV 单测
│   ├── test_server.py              # 本地服务安全边界、锁重试、gzip/ETag 与热重载单测
│   ├── test_frontend.mjs           # 前端核心逻辑与 API 客户端 Node 单元测试
│   └── test_frontend_ui.mjs        # 前端 UI、抽屉视图模型、图表与样式回归测试
└── data/                           # （已被 .gitignore 忽略）本地采集生成的个人数据与缓存
```

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
