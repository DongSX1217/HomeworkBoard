# 架构说明（重构后）

## 1. 总览

```text
浏览器
  │
  ▼
app.py ──► homeworkboard.create_app()
              │
              ├─ 配置：homeworkboard/config.py + 本地 config.py + data/settings.json + 环境变量
              ├─ 会话：FileSessionInterface（data/sessions/）
              ├─ 服务容器：app.extensions["hb"] = Services(...)
              ├─ 路由：homeworkboard/blueprints/*（10 个蓝图）
              └─ Web 层：homeworkboard/web.py（守卫、错误页、响应头、模板全局量）

请求生命周期（web.py 中 before_request 按注册顺序执行）
  1. guard_banned_ip      IP 封禁（data/ips.json）
  2. guard_static_files   /static/ 公共白名单以外需要登录
  3. guard_private_area   /902504*（除 /auth）与 /api/solve 需要登录
  4. guard_csrf           所有 POST/PUT/PATCH/DELETE 校验 CSRF
  5. homework.gate        作业板维护/可选登录开关（蓝图级）
  → 视图（蓝图）→ 服务层 → JsonFile/TextFile 原子读写 → 响应
  → after_request：安全头、私有路径 no-store、受保护静态文件沙箱 CSP
```

设计原则：

- **路由薄、服务厚**：蓝图负责参数提取、会话/Flash、重定向和 JSON 响应；业务规则与持久化在 `services/`。
- **显式依赖**：服务容器在应用启动时构建一次，测试可通过 `app.extensions["hb"]` 直接 mock。
- **数据格式向后兼容**：保留 `data/` 下原文件名与结构，便于平滑升级与回滚。
- **默认安全**：调试关闭、无硬编码密钥、机密从环境/本地忽略文件读取、默认拒绝匿名访问受保护区域。

## 2. 模块职责

| 模块 | 职责 |
|---|---|
| `homeworkboard/__init__.py` | `create_app()`：加载配置、应用 `data/settings.json` 中未被环境变量锁定的项、生成 `SECRET_KEY`、绑定静态目录、安装会话接口、构建服务、注册 Web。 |
| `homeworkboard/config.py` | 所有可配置项及默认值；`Config` / `DevelopmentConfig` / `ProductionConfig` / `TestingConfig`；`parse_list()` / `parse_ports()`。 |
| `homeworkboard/sessions.py` | 服务端文件会话；Cookie 只保存 `itsdangerous` 签名的 `{sid}`；登录/退出轮换 sid；`revoke_user_sessions()` 改密时撤销其它会话。兼容 Flask 2.3.x / 3.1.x：`get_cookie_partitioned` 与 Cookie `partitioned` 参数按运行时能力检测，旧版自动省略；`Vary: Cookie` 有降级写法。 |
| `homeworkboard/security.py` | scrypt 密码哈希/校验、配置密钥校验、`validate_new_password`、`RateLimiter`、`FailureThrottle`、CSRF、`login_required`、安全 `next`、客户端 IP、会话提权标记。 |
| `homeworkboard/storage.py` | `JsonFile`（进程内文件锁 + 临时文件 + `os.replace` 原子写）、`TextFile`、JSONL 追加日志、`DataPaths`。 |
| `homeworkboard/sanitize.py` | 富文本白名单净化：保留基础格式标签/安全链接/图片；删除脚本、事件属性、iframe、SVG 等；换行转换为 `<br>`。 |
| `homeworkboard/web.py` | 蓝图注册；四个请求守卫；统一 HTML/JSON 错误响应；模板全局量（`current_user`、`csrf_token()` 等）；安全响应头与缓存策略；静态文件 CSP 沙箱。 |
| `homeworkboard/services/__init__.py` | `Services` 数据类与 `build_services(app)`；`get_services()` / `get_config()`。 |
| `homeworkboard/blueprints/*` | URL 路由，保持原路径；endpoint 改为 `蓝图.函数`。 |

## 3. 服务层

| 服务 | 数据文件 | 要点 |
|---|---|---|
| `AuthService` | `students.json`、`password.json`、`logs/login.log`、`logs/operation.log` | 启动迁移明文→哈希；登录失败双维度限流；统一错误文案；改密/重置；`login` 审计不记录密码。 |
| `AccessService` | `ips.json` + `ADMIN_IPS` | `banned_ips`、`禁止编辑公告`、`admin_ips`；IP 规则校验/增删；`is_admin()` 综合账号管理员与 IP/本机直连管理员；本地直连管理员仅在无代理头时生效。 |
| `AdminService` | `admins.json` + `ADMIN_ACCOUNTS` | 管理员学号判定；本地配置账号（不可从页面移除）与页面添加账号合并；添加时校验学号存在于学生目录。 |
| `SettingsService` | `settings.json` | 可编辑设置白名单与校验；启动时覆盖默认配置（环境变量优先）；页面保存后立即写入 `app.config` 并更新 `MAX_CONTENT_LENGTH`。 |
| `FileService` | `static/`（只读） | 路径规范化与 `resolve()` 越界检查；列出目录；预览类型分类；文本截断读取；安全响应头计算；公共资源白名单。 |
| `UploadService` | `static/uploads/`、`logs/upload.log` | 目录/文件名净化；单文件上限；月配额；重名追加；保留原日志格式。 |
| `NoticeService` | `notices.json`、`logs/operation.log` | 字段校验；净化；服务端生成 id/date；编辑按 id 更新。 |
| `FunContentService` | `logs/input.log`、`logs/operation.log` | 30 秒 / 每日 15 条限制；匿名仅隐藏前端身份；`content_html` 净化输出；所有者/管理员删除权限。 |
| `HomeworkService` | `submissions.json`、`labels.json`、`subjects.json`、`global_words.json` | 分组、CRUD、确认流程、清空密码哈希校验、标签/科目/常用词；维护状态由蓝图 gate 控制，服务本身不感知。 |
| `AIService` | `chat_history.json`、`public_chat_history.json`、`qa_prompt.json`、`private_prompts.json`、`system_prompt.txt`、`public_system_prompt.txt`、`logs/prompt.log` | 对话历史读写、上下文构建（不重复当前消息）、流式/非流式模型调用；AI 设置密码验证/限流；消息/验证/AI 频率限制；私有/公共清空权限。私人提示词按 `姓名_学号` 独立保存于 `private_prompts.json`，未设置时回退旧全局 `system_prompt.txt`；公共提示词与问答全局共享。 |
| `GamesService` | 内存状态（进程级） | 猜词/传话示例与历史上下文、清空缓存、Levenshtein 相似度兜底、评分历史。 |
| `SolveService` | 无持久化 | 图片校验/16MB 上限；OCR→答案解析两步 SSE；错误仅返回通用文案。 |
| `NewsService` | 内存缓存 | 抓取 `news.cn` 头条；5 分钟成功缓存、30 秒失败缓存；超时与异常降级。 |
| `AuditLogger` | `logs/operation.log`、`login.log`、`prompt.log`、`upload.log` | 统一 JSONL 追加；不接收密码/令牌。 |

## 4. 路由与蓝图表

| 蓝图 | 路由 |
|---|---|
| `main` | `/`、`/home`、`/api/news`、`/favicon.ico`、`/clock`、`/countdown`、`/class_schedule`、`/image`、`/healthz` |
| `auth`（前缀 `/902504`） | `/auth`（GET/POST）、`/logout`（POST）、`/password`（GET/POST） |
| `fun`（前缀 `/902504`） | `/` 与 `""`（功能中心）、`/submit`、`/view`、`/delete_input`（POST）、`/upload` |
| `ai`（前缀 `/902504`） | `/ai-chat`、`/ai-settings` |
| `solve` | `/902504/solve`、`/902504/api/solve`（POST）、旧别名 `/api/solve`（POST，登录 + CSRF） |
| `files` | `/file`、`/api/files`、`/files/view/<path>`、`/files/raw/<path>`、`/files/download/<path>` |
| `notice` | `/notice`、`/notice/api`（GET/POST JSON；管理员账号可绕过 IP 编辑限制与写频率限制） |
| `admin`（前缀 `/902504`） | `/admin`（GET/POST：站点设置、管理员账号增删、IP 规则、重置学生密码、清空公共聊天） |
| `games` | `/new-year`（含 `/`、`/index`）、`/new-year/charades`、`/new-year/whisper-game`、AI/清空/评分 API |
| `homework` | `/homework`、`/api/homework`、`/api/subjects`、`/api/global_words`、`/homework/publish`、`/homework/edit/<id>`、`/homework/delete/<id>`（POST）、`/homework/delete_confirm/<id>`、`/homework/clear/all`（POST）、`/submissions`、`/label/edit`、`/subjects` |

`/static/<path>` 与 `/favicon.ico` 由 Flask 内置静态处理（工厂将 `app.static_folder` 与 `STATIC_DIR` 对齐），前置守卫与响应头统一在 `web.py` 中处理。

## 5. 访问控制顺序细节

1. **IP 封禁**：所有请求先检查 `banned_ips`；命中返回 403（JSON 请求返回 JSON）。
2. **静态资源**：`/static/` 路径若不在公开白名单且未登录：
   - 文档导航（`Sec-Fetch-Dest: document` 或 Accept 明确包含 `text/html`）→ 302 到登录页并带 `next`；
   - 其它（`Accept: */*`、样式/脚本/图片请求、XHR）→ 401 文本/JSON，避免把登录页 HTML 当作资源返回。
3. **私有区域**：`/902504*`（`/902504/auth` 除外）与 `/api/solve` 未登录 → HTML 302 或 JSON 401。
4. **CSRF**：仅对已匹配路由的非安全方法校验；未知 URL/不支持的方法留给 404/405。登录页与所有表单内嵌 token；AJAX 用 `X-CSRF-Token`。
5. **作业维护门**：`HOMEWORK_MAINTENANCE=1` 时整块 503，不触达服务层写操作；`HOMEWORK_REQUIRE_LOGIN=1` 时未登录 302/401。
6. **管理员权限**：账号管理员（`ADMIN_ACCOUNTS` + `data/admins.json`）可访问 `/902504/admin`、删除他人提交、清空公共聊天、免密查看/编辑 AI 公共提示词与预设问答、绕过公告 IP 限制与写频率限制；IP/本机直连管理员保留删除他人提交、清空公共聊天与访问管理后台的兼容行为。所有管理操作写入操作日志。

响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Referrer-Policy: same-origin`、`Permissions-Policy`、`Content-Security-Policy: frame-ancestors 'self'`；受保护 HTML/SVG/XML 静态文件额外 `sandbox` CSP；HTTPS 下加 HSTS。`/902504*`、`/files/*`、`/file`、`/api/*` 默认 `Cache-Control: no-store`；其它受保护静态文件 `private, no-store`。

## 6. 文件中心与预览

- `FileService._normalize_parts`：拒绝 NUL、反斜杠、`..`、盘符/流语法；解析后的真实路径必须仍在 `static/` 内（`Path.resolve()` 跟随符号链接后校验）；列表时跳过符号链接项。
- 预览分类：
  - 图片：png/jpg/jpeg/gif/webp/bmp/ico/avif/svg → `<img>` 指向 `/files/raw/...`
  - PDF → `<iframe>` 指向 raw
  - 文本/代码/JSON/CSV/Markdown/日志等 → 服务端截断读取（默认 512KB）后由 Jinja 转义展示
  - HTML → 默认源码展示 + `<iframe sandbox>` 与“新窗口沙箱打开”
  - 音频/视频 → 原生标签
  - 其它（docx/pptx/zip 等）→ 下载提示
- `/files/raw/...`：使用 Flask `send_file` 内联返回；HTML/SVG/XML 强制 `Content-Security-Policy: sandbox`（无 `allow-scripts`），`Cache-Control: private, no-store`，`nosniff`。
- `/files/download/...`：`as_attachment=True`，`Content-Disposition: attachment`。
- 直接 `/static/...`：登录后可访问；HTML/SVG/XML 同样在 `after_request` 中覆盖为 `sandbox` CSP，防止直接打开上传 HTML 执行脚本。

## 7. 数据与一致性

- 所有 JSON 写采用“临时文件 + `fsync` + `os.replace`”，并按文件路径加锁；同一文件仅由一个服务持有 `JsonFile` 实例（`audit` 的 JSONL 为追加写锁）。
- 读损坏的 JSON 不会崩溃：记录错误并返回默认值；后续写入可能覆盖损坏文件，请从备份恢复。
- `input.log` 历史上是 JSON 数组而非 JSONL；`FunContentService` 保持该格式。其它 `logs/*.log` 为 JSONL。
- 日志中可能包含用户提交内容/提示词（按原设计用于审计）；不记录密码、CSRF token、会话 sid。请限制 `data/` 权限并勿公开。
- 会话文件：`data/sessions/<sha256(sid)>.json`，内容 `{"data": {...}, "expires_at": epoch}`；登录/退出轮换 sid，旧文件在响应保存时删除；过期文件在下次打开时删除；可用 `python manage.py check` 查看配置，手动清理 `data/sessions/` 会让所有用户重新登录。
- 限流器为进程内存结构，重启后清零、多 worker 不共享。

## 8. 测试与审计脚本

- `tests/support.py` 的 `AppEnv` 创建隔离 `DATA_DIR`、临时 `STATIC_DIR`（小样本文件）与 `TestingConfig`；客户端请求通过真实 WSGI 栈。
- 测试直接 mock `services.ai.openai` / `openai_stream` / `games.generate_word` 等，不访问外部网络。
- 模板/JS 静态审计（开发时执行）：渲染公共页、登录后页与恢复后的作业板页，检查内联脚本 `node --check`、POST 表单 CSRF 隐藏字段、重复 DOM id、`/static/` 引用存在性；结果 0 问题。
- 运行：`python -m unittest discover -s tests -t . -v`（共 137 项，含管理员账号/后台/运行时设置/端口解析测试）。
- 版本兼容：测试同时覆盖 Flask 3.1.3 / Werkzeug 3.1.9 与 Flask 2.3.3 / Werkzeug 2.3.8；后者没有 `get_cookie_partitioned` 和 `partitioned` Cookie 参数，由 `tests/test_sessions_compat.py` 专门模拟/验证。

## 9. 已知限制与后续建议

1. 按“兼容优先”决定保留默认密码 `0000`、4–16 位规则与自助重置；建议后续改为首次登录强制改密并提高强度要求。
2. AI 设置密码仍为原低熵口令（902504 / 90250400）的哈希；能访问源码/配置的人可离线猜测。建议改成强随机密码并定期轮换。
3. 公告编辑仍沿用“公开、按 IP 黑名单限制”的旧模型；如需更严格，可改为登录后或管理员专用。
4. 限流、会话与 JSON 存储面向单进程；多 worker 部署前需迁移到共享存储/数据库。
5. `data/secret.json` 未被使用，建议删除或轮换；`data/logs` 可能含敏感提交内容，请限制访问。
6. 文件中心每次实时扫描目录；超大目录（数万文件）可考虑缓存/分页。
7. 旧 `static/202510/07/1.html` 等页面作为用户内容受登录 + 沙箱保护；如需公开分享，请单独评估。
8. 外部依赖：`news.cn`（新闻）、DashScope/OpenAI 兼容接口（AI）；不可用时对应功能降级，不影响其余站点。
