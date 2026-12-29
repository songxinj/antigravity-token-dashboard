# Architecture, Data Model & Local API

> [← 返回中文 README](../README.md) | [← Back to English README](../README_EN.md)

本文档汇总 **Antigravity Token Dashboard** 的底层数据采集口径、Protobuf 解析规则、工具调用模型、本地 HTTP API、安全边界与模块化源码结构，供二次开发、安全审计与贡献者参考。

---

## 数据来源与字段口径

默认数据根目录为 `~/.gemini/antigravity`（Windows 下通常为 `C:\Users\<用户名>\.gemini\antigravity`，可通过 `--root` 覆盖）：

- **主数据源（原生对话数据库）**：单趟 `os.scandir()` 扫描 `<root>/conversations/*.db`（默认根目录同时汇总 `antigravity-ide` 与 `antigravity-cli`，并收集 `.db-wal` 统计属性；同一 `conversation_id` 跨目录并存时按有效文件大小、更新时间与目录优先级自动择优，首选库为空或不可读时自动尝试兄弟库）：
  - **计费字段与上下文阈值（`gen_metadata`）**：采用单遍按需过滤 Protobuf 解析器读取计费子结构 `u = w[4]`，其中 `u[2]` 为纯未缓存输入 `input_tokens`、`u[3]` 为 `output_tokens`（含思考 Token）、`u[5]` 为 `cache_read_tokens`，`u[1]` 为 `ModelOrAlias` 模型枚举号（仅用于模型映射，绝不计入输入 Token），自动过滤三项全为 `0` 的空步；同步解析 `w[9][10][4]` 按模型窗口记录有效的上下文压缩阈值 `ctx_limit`。
  - **严格优先级模型规范化**：按 **权威枚举号 `MODEL_ENUM_MAP[u[1]]` → 精确执行/日志模型 ID `MODEL_ID_MAP[w[19]]` → 模型族 + 词边界档位正则（`XHigh` 优先于 `High`）** 规范化模型名，防止父会话 UI 标签 `w[21]`（含 `Orchestrator` 标签）跨家族覆盖实际执行模型。
  - **计费步骤与工具调用全量覆盖**：
    - `step_type = 14`：统计用户消息数 `user_msgs`。
    - `step_type = 15`：常规规划响应时间戳关联与兜底链，标记 `kind = 0`。
    - `step_type = 23`（**原生 DB 上下文压缩直接计费**）：支持 `status ∈ {3, 5, 6}`，保留 `steps.metadata[9]` 中的真实计费模型与 Token，单语句内联排除早期 `< 1000` Token 的纯标题初始化检查点，标记 `kind = 1`；并与 `transcript.jsonl` `CHECKPOINT` 按 `step_index` 去重互补。
    - `step_type = 85`（**浏览器子代理 `browser_subagent` 计费**）：覆盖携带非零 `steps.metadata[9]` Token 的调用，严格按 `u[1]` 映射模型，标记 `kind = 2`（不计入主会话上下文水位，不计入速度样本）。
    - `step_type NOT IN (14, 15, 23)`（**工具调用步骤提取**）：提取工具名称、执行耗时 `dur_s` 与执行状态 `status`（`0 = 成功`, `1 = 错误`, `2 = 取消`, `3 = 其他`），并将所属轮次的模型与计费 Token 按步骤归因至工具调用记录。
  - **9 元组 `records` 与 9 元组 `tool_calls` 数据格式**：
    - `records` 每行采用 `[ts_epoch_sec, convIdx, modelIdx, input, cache_read, output, dur_s, kind, ttft_s]`。同秒多步按会话内因果序号保序。`kind` 为 0、1、2 时分别表示常规、上下文压缩、浏览器子代理。末列独立保存首文本延迟（秒），缺失值不纳入分位数统计。
    - `tools` 与 `tool_calls`：顶层 `"tools"` 维护工具名索引表，每条 `"tool_calls"` 采用 **9 元组 `[ts_epoch_sec, convIdx, modelIdx, toolIdx, dur_s, status, input, cache_read, output]`**。
- **空库日志回退与分段去重**：若原生 `.db` 无常规 `gen_metadata` 记录，自动回退读取同源 `transcript.jsonl`（同步恢复轮次记录与均摊 Token 的工具调用记录，支持 `step_index` 回退分段去重）；缺失模型字段的早期日志归类为 `"未记录模型 (旧日志)"`。
- **跨目录会话标题恢复、Swarm 标题与精准子代理判定**：
  - 默认根目录下合并读取 `antigravity`、`antigravity-ide`、`antigravity-cli` 的 `conversation_summaries.db` 及 `brain/*/.system_generated/swarm/members.json`，并以线性复杂度清洗 `<USER_REQUEST>` 包装标签。
  - **仅对真实子代理（`is_true_subagent`: `parent` 非空且 `agent` 非空或 `user_msgs == 0`）执行父链工作区继承与父子归并**；人类通过 `@[Quote]` 创建的独立对话保留自身真实工作区，杜绝工作区污染与误归并。
- **增量缓存与 SQLite 聚合索引**
  - `data/.collect_cache.sqlite` 保存会话指纹、元数据和输出摘要（缓存数据库版本 1，缓存内容版本 13）。旧版 `.collect_cache.json` 用于迁移。`data/dashboard.sqlite` 使用 Schema v4，在 `records` 中新增 `ttft_s`。
  - 采集产物准备完成后经 `.manifest` 持久化与 `fsync` 原子切换，中途异常自动回滚；元数据、源文件与现有输出均未变化时返回 `unchanged: true`，零变更短路复用已有快照。

---

## 统计与费用口径说明

- **总 Token** 按 `input + cache_read + output` 计算。概览主卡并排显示简写和精确值，宽度不足时换行。缓存命中率为 `cache_read / (input + cache_read)`，与缓存占总 Token 的比例分母不同。
- **配色与交互** 由 `assets/styles/tokens.css` 定义深浅主题。图表通过 `getSemanticColors()` 读取同一组 CSS 变量。用量、趋势和费用图例共用 `--c-input`、`--c-cache`、`--c-output`。悬停标题查看定义，悬停曲线查看分桶数据。只有「输出速度」标题触发速度区跳转。
- **参考费用估算**：底层 `.db` 未单独落盘 `cache_creation_input_tokens`，费用估算不含显式缓存写入溢价及长上下文阶梯倍率，仅供参考；支持按模型家族自定义单价（持久化至 `data/settings.json` 并同步缓存于 `localStorage`）。
- **KPI 环比（PoP Delta）**：`今天`、以今天结尾的多日预设及自定义时间区间自动对齐同期等长日内进度；历史不足两倍跨度时自动隐藏不完整对比。
- **输出速度** 以有效样本的 `Σoutput_tokens / Σdur_s` 计算，单位为 tok/s。总耗时包含首文本等待和流式输出。中断、错误、压缩与浏览器子代理不计入速度样本。
- **首 Token 延迟（TTFT）** 取独立记录的首文本等待时间。仅统计有输出、总耗时为正且 `0 < ttft_s <= dur_s + 0.005` 的记录。旧快照缺少该字段时不从总耗时推算。
  - `GET /api/overview` 的 `speed` 对象返回 `ttft_samples`、`ttft_p50_s`、`ttft_p90_s`、`ttft_avg_s`、`ttft_valid_sum_s`、`ttft_bins` 和 `ttft_trend`（`labels`、`tooltip_labels`、`p50`、`p90`）；`/api/conversations` 与 `/api/conversations/<conv_id>` 同步返回会话级、模型级、子代理级 TTFT 汇总及逐轮 `timeline.ttfts`。分位数以秒为单位。
  - 按首末有效样本的时间跨度分桶。最多 6 小时按 10 分钟，超过 6 小时至 24 小时按小时，更长区间按本地日期分组。空桶保留 `null`，概览曲线连接相邻的有效点，缺失时段不计为零。

---

## 只读安全与网络边界

- **本地数据源严格只读**：
  - 对 `conversation_summaries.db` 与原生对话库 `conversations/*.db` 均使用 SQLite 只读 URI 模式（`?mode=ro`，遇到瞬时锁竞争自动单层退避重试；只读目录无活跃 `-wal` 时支持 `?mode=ro&immutable=1` 回退），绝不修改原数据库业务表或历史记录。
  - **SQLite WAL 模式说明**：当目标库处于 WAL（Write-Ahead Logging）模式时，SQLite 驱动在以 `?mode=ro` 协调共享读锁期间仍可能读写同目录的 `-shm` 共享内存锁索引；采集脚本本身不向源目录写入任何业务文件。
  - 对 `transcript.jsonl` 与 Swarm `members.json` 仅做只读解析，不创建、修改或删除源目录下的任何文件。
- **本地 HTTP 服务网络访问边界（`http://127.0.0.1:<port>`）**：
  - 本地服务仅监听 `127.0.0.1`，统计与筛选在本机执行。账户额度独立于用量筛选。后端检测到本机 `agy` 后可执行 `agy usage --json`，CLI 可能使用当前登录状态联网。未检测到 CLI 时本地统计仍可用。
  - 服务端全站强制下发 `Content-Security-Policy: ... connect-src 'self'`，浏览器前端**绝不直接发起外部网络请求**；实时汇率与参考模型单价同步严格仅由后端 `server_core/pricing/` 代理发起（强制公开 HTTPS、限制最多 3 次重定向、对域名与重定向目标执行 `getaddrinfo` 公网 IP 校验与连接绑定、并受单次操作与总挂钟预算双重超时约束）。

---

## 本地服务 API 与安全策略

`server.py` 基于 Python 标准库 `BaseHTTPRequestHandler` + 有界并发 `ThreadingHTTPServer`，仅监听 `127.0.0.1`：

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/health` | 健康检查（返回 `{"ok": true, "app": "antigravity-token-dashboard"}`） |
| `GET /api/meta` | 返回数据集元信息、`data_version`、全局模型、工具与工作区列表 |
| `GET /api/overview` | 按时间范围、时区、模型与工作区聚合 KPI、环比、趋势、热力图、输出速度、TTFT 与工具调用汇总 |
| `GET /api/heatmap` | 独立查询活跃热力图 |
| `GET /api/quota` | 优先读取本地快照。无缓存时首次查询触发后台加载。已有缓存超过 60 秒时标记为过期，轮询只读取结果 |
| `POST /api/quota/refresh` | 刷新账户额度，支持 `async` 和 `force` 参数。并发请求复用进行中的刷新任务 |
| `GET /api/conversations` | SQLite 窗口函数单趟服务端分页、全列排序（含 `sort=ttft`）与跨主会话/子代理搜索 |
| `GET /api/conversations/<conv_id>` | 抽屉懒加载（`rollup=1` 主会话归并 / `rollup=0` 子代理下钻，含模型、工具、TTFT 与逐轮时间线） |
| `POST /api/sync` | SQLite 原地增量同步（`?full=1` 或 `{"full": true}` 全量冷扫重建；数据变更时直接内联最新 `meta` 省去二次往返） |
| `POST /api/pricing/sync` | 在线同步公开 USD/CNY 汇率与参考模型定价（支持 `{"families": [...]}`） |
| `GET/POST /api/settings` | 读写本地持久化的价格与偏好配置（`data/settings.json`，损坏自动备份告警） |
| `GET /assets/bundle.css` / `/assets/bundle.js` | 零构建内存拼包静态资源（按文件 mtime 自动失效，访问 `/?raw=1` 可切回逐文件调试） |

**安全与性能边界**：
- Windows 启用 `SO_EXCLUSIVEADDRUSE` 防端口双开，并发连接由信号量限制上限（默认 `64`）；
- 全动词严格校验本地 `Host` 白名单，读写接口校验 `Sec-Fetch-Site` 与 `Origin`（当两者同时缺失时强制要求 `POST` 携带 `Content-Type: application/json`），限制 `64KB` 请求体上限、`10s` 读取超时，畸形 JSON 请求体统一返回 `400`，异常脱敏返回 `500`，文件瞬时换库锁冲突返回 `503`（`Retry-After: 1`）；
- 全站下发严格 `CSP`（`script-src 'self'; connect-src 'self'`）、`X-Frame-Options: DENY`、`Cross-Origin-Resource-Policy: same-origin` 与 `Referrer-Policy: no-referrer`；静态资源采用白名单与真实路径边界校验；
- 内置 `gzip`、强 `ETag`/`304`、容量与字节数双有界静态文件缓存、防 TOCTOU 代际号 API LRU 缓存，以及基于 AST 拓扑排序的 `collector/**` 嵌套子包隔离原子热重载。

---

## CLI 参数与进阶用法

```bash
# 增量采集 / 全量重建 / 指定数据目录
python collect.py
python collect.py --full
python collect.py --root "C:\Users\<username>\.gemini\antigravity" --out "./data"

# 启动本地服务（自定义端口、不自动弹浏览器、启动时进程内增量同步或指定数据目录）
python server.py --port 8765
python server.py --port 8765 --no-browser
python server.py --port 8765 --sync-on-start --allow-missing-default-root
python server.py --root "C:\Users\<username>\.gemini\antigravity" --out "./data"
```

---

## 运行测试与检查

项目全部测试零外部依赖（GitHub Actions 会在 Ubuntu、Windows 与 macOS 的 Python 3.9 / 3.11 矩阵上自动执行）：

```bash
# Python 递归语法检查与单元测试（-B 避免生成 __pycache__）
python -B -c "import ast, pathlib; [ast.parse(p.read_text('utf-8'), str(p)) for d in ('collector', 'server_core', 'tests') for p in pathlib.Path(d).rglob('*.py')]"
python -B -m unittest discover -s tests -v

# 前端递归语法检查与单元测试（需 Node.js 18+）
python -B -c "import subprocess, pathlib; [subprocess.run(['node', '--check', str(f)], check=True) for f in sorted(pathlib.Path('assets').rglob('*.js'))]"
node --test tests/test_frontend.mjs tests/test_frontend_ui.mjs
```

---

## 完整文件结构

```text
antigravity-token-dashboard/
├── .github/workflows/ci.yml        # GitHub Actions 跨平台 CI（Ubuntu + Windows + macOS，Python 3.9 / 3.11）
├── .gitattributes                  # 跨平台换行符规范（.bat=CRLF，.sh 与源码=LF）
├── .gitignore                      # 忽略本地 data/ 个人数据、SQLite 与缓存文件
├── LICENSE                         # MIT 开源协议
├── README.md                       # 中文项目主页
├── README_EN.md                    # 英文项目主页
├── docs/
│   ├── ARCHITECTURE.md             # 底层架构、采集口径、工具模型与本地 API 文档
│   └── screenshots/                # README 演示截图（基于虚拟数据渲染，无隐私泄露）
├── refresh.bat                     # Windows 一键探测在线刷新或采集启动脚本（CRLF）
├── refresh.sh                      # macOS / Linux 一键探测在线刷新或采集启动脚本（LF）
├── collect.py                      # 采集 CLI 入口与向后兼容公共门面
├── collector/                      # 模块化只读采集与 SQLite 查询包（顶层保留向后兼容门面）
│   ├── core/                       # 基础常量、模型规范化、分位数数学、Protobuf 解析器与 SQLite 只读锁工具
│   ├── ingest/                     # 数据源探测、元数据与标题清洗、原生 DB 解码、Transcript 回退与增量缓存
│   ├── storage/                    # 快照发布、SQLite v4 建库与增量更新、缓存迁移
│   ├── queries/                    # DST 安全时区与 PoP 计算、参数规范化、快照/概览 SQL、趋势/工具/分页/抽屉聚合查询
│   └── *.py                        # 兼容门面（models/proto/metadata/discovery/native_db*/transcript*/sources/cache/db*/outputs/pipeline/query*）
├── server.py                       # 本地 HTTP/1.1 CLI 启动入口（委托 server_core/）
├── server_core/                    # 本地服务端核心包（纯标准库，低耦合高内聚）
│   ├── __init__.py                 # 包初始化
│   ├── http_base.py                # SecureHttpHandler：HTTP/1.1 传输、安全头、同源/JSON 守卫与缓存响应原语
│   ├── http_server.py              # DashboardHTTPServer：127.0.0.1 独占绑定与信号量有界并发容器
│   ├── handler.py                  # DashboardHandler：读写路由分发与瞬时锁 503 降级响应
│   ├── runtime.py                  # CollectRuntime：热重载状态、并发锁与依赖注入容器
│   ├── request_guards.py           # Host/Origin/Sec-Fetch-Site/JSON Content-Type 校验与有界请求体读取
│   ├── api.py                      # SQLite 查询执行、单日今日 ETag 一致性与 /api/sync 响应封装
│   ├── api_cache.py                # 代际防 TOCTOU 的有界 API 响应 LRU 缓存
│   ├── launcher_probe.py           # refresh.bat / refresh.sh 单进程端口、/api/health 与 /api/sync 探测 CLI
│   ├── quota.py & quota_parse.py   # CLI 额度解析、后台刷新与 data/quota_cache.json 缓存
│   ├── bundle.py                   # 零构建内存 CSS/JS 拼包、预解析路径缓存与模板实时组装
│   ├── html_assembler.py           # 声明式 HTML 片段内存组装器（templates/ -> 实时响应）
│   ├── cache.py                    # 字节有界静态文件 LRU、DB 版本缓存与瞬时锁识别重试
│   ├── pricing/                    # 实时汇率与参考单价同步子包
│   │   ├── __init__.py             # 定价子包公共导出与动态目录属性门面
│   │   ├── catalog.py              # pricing-catalog.js 按 mtime 动态热加载与候选模型映射
│   │   ├── ssrf_guard.py           # SSRF URL、公网 IP 范围与 DNS 校验守卫
│   │   ├── http_client.py          # IP 绑定 TLS 连接、受限重定向与总挂钟超时流读取器
│   │   └── fetchers.py             # 多源 USD/CNY 汇率降级、OpenRouter 单价同步与异常脱敏
│   ├── pricing.py                  # 向后兼容文件级定价门面
│   ├── reload_graph.py             # collector/** 递归扫描、AST 运行时导入提取与拓扑排序
│   ├── reload.py                   # 可重入读写锁与 collector/** 隔离原子热重载执行器
│   ├── settings.py                 # data/settings.json 白名单校验、损坏备份告警与原子持久化
│   ├── atomic_io.py                # 原子落盘与跨平台安全写入原语
│   ├── http_negotiation.py         # HTTP 内容协商、ETag 与静态资源严格白名单解析
│   ├── win_terminal.py             # Windows 终端启动辅助
│   ├── win_console_probe.py        # Windows 控制台环境探测
│   └── support.py                  # HTTP 辅助与兼容性重导出
├── templates/                      # 模块化 HTML 源码（shell.html 与 partials/*.html，服务端实时内存组装）
├── assets/                         # 零构建前端资源（服务端内存拼包 /assets/bundle.css 与 /assets/bundle.js）
│   ├── theme-init.js               # 首屏无闪烁同步主题初始化脚本（零内联脚本）
│   ├── style.css & styles/         # 基础层与模块化双主题样式表
│   ├── charts.js & charts/         # 零 innerHTML 纯 SVG 图表引擎与组件库
│   └── app.js & app/               # 模块化前端应用引擎（core/data/filters/pricing/views/table/drawer/sync 等）
├── tests/                          # 零外部依赖跨平台自动化回归测试套件（Python unittest + Node test）
└── data/                           # （已被 .gitignore 忽略）本地采集生成的个人数据与缓存
```
