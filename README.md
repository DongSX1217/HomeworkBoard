# HomeworkBoard

人大附中三亚学校高二年级班级网站（Flask）。本仓库在保留 Flask 的前提下完成了架构重构、全站界面统一、访问控制与密码安全加固。

## 当前状态

- **作业公告板：暂停维护**。`/homework`、发布/编辑/删除、提交记录、标签与科目管理等全部作业相关页面与 API 统一返回“暂停维护”提示（HTTP 503）；历史数据与旧功能代码完整保留，可用配置开关一键恢复。
- **`/902504` 及其所有子页面/接口：需要登录**。入口为 `/902504/auth`，登录后进入功能中心。
- **文件中心：覆盖整个 `static/` 目录，预览与下载均需登录**；仅保留极少数站点运行必需的公共资源（见下文）。
- **全站页面统一为主页风格**：共用页头、导航、页脚、卡片/表单/按钮组件与配色。
- 密码改为不可逆哈希存储，使用服务端会话、CSRF 校验、登录限流与更严格的输入/文件处理。
- **管理员后台**：默认管理员账号 `90250404`、`90250400`（可在 `config.py` / `ADMIN_ACCOUNTS` 配置），登录后访问 `/902504/admin` 可调整站点设置、增删管理员账号、维护 IP 规则、重置学生密码与清空公共聊天。
- 开发服务器 `python app.py` 默认同时监听 **2026 与 2027** 两个端口（可用 `PORTS="2026,2027"` / `PORT=2026` 覆盖）。

## 界面预览

以下截图使用真实站点与 `测试账号 / 90250400` 通过 Edge 无头浏览器生成（2026-12-27），仅用于展示统一后的界面；截图位于 [docs/screenshots](docs/screenshots)。

| 首页（匿名） | 登录页 |
|---|---|
| ![首页](docs/screenshots/home.png) | ![登录页](docs/screenshots/login.png) |

| 功能中心（登录后） | 文件中心（整个 static） |
|---|---|
| ![功能中心](docs/screenshots/auth-index.png) | ![文件中心](docs/screenshots/auth-file-dir.png) |

| AI 设置 | AI 聊天 |
|---|---|
| ![AI 设置](docs/screenshots/auth-ai-settings.png) | ![AI 聊天](docs/screenshots/auth-ai-chat.png) |

| 题目解析 | 文件预览（HTML 源码 + 沙箱） |
|---|---|
| ![题目解析](docs/screenshots/auth-solve.png) | ![文件预览](docs/screenshots/auth-preview-html.png) |

| 作业板维护页 | 元旦联欢会 |
|---|---|
| ![维护页](docs/screenshots/maintenance.png) | ![元旦](docs/screenshots/newyear.png) |

| 手机端首页 |
|---|
| ![手机首页](docs/screenshots/mobile-home.png) |

> 截图为静态展示，实际页面交互（登录、文件筛选、AI 流式对话等）已通过自动化测试与浏览器控制台检查。

## 快速开始

环境：Python 3.10+（开发与测试使用 3.14）。Flask 支持 **2.3.x 与 3.1.x** 两个系列：本地测试使用 Flask 3.1.3 / Werkzeug 3.1.9，并已额外用 Flask 2.3.3 / Werkzeug 2.3.8 跑通全部测试（旧版没有 `get_cookie_partitioned` 与 Cookie `partitioned` 参数，代码已做兼容）。

```powershell
# 1. 安装依赖（建议在虚拟环境中）
python -m pip install -r requirements.txt

# 2. 配置密码哈希 / 密钥（见“配置”一节；本地已有 config.py 时可直接沿用）
#    可选：复制 config.example.py 为 config.py 并填写哈希；
#    或设置环境变量 AI_SYSTEM_SEE_PASSWORD_HASH 等。

# 3. 启动
python app.py
# 默认同时监听 0.0.0.0:2026 与 0.0.0.0:2027，浏览器访问 http://127.0.0.1:2026/ 或 :2027/
```

首次启动时会：

- 自动创建 `data/logs/`、`data/sessions/`、`static/uploads/` 等目录；
- 若未配置 `SECRET_KEY`，在 `data/.secret_key` 生成并持久化 64 位十六进制密钥；
- 将 `data/password.json` 中的旧明文密码迁移为 `scrypt` 哈希（原密码继续有效，见“数据迁移”）。

## 配置

配置优先级：**环境变量 > 本地 `config.py` > 管理员页面保存的 `data/settings.json` > `homeworkboard/config.py` 默认值**。`config.py` 已被 `.gitignore` 忽略，仓库只提供 [config.example.py](config.example.py)。管理员页面修改的站点设置保存在 `data/settings.json` 并立即生效；若同名环境变量已设置，则该字段始终以环境变量为准（页面会标注“由环境变量锁定”）。

常用环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `FLASK_CONFIG` | `default` | `development` / `production` / `testing` / `default`，或本地 `config.py` 的映射 |
| `FLASK_DEBUG` | `0` | 设为 `1` 开启调试；**生产环境不要开启** |
| `SECRET_KEY` | 自动生成 | 用于签名会话 ID；多实例部署时需共享同一值；也可写入 `data/.secret_key` |
| `HOST` / `PORT` / `PORTS` | `0.0.0.0` / `2026,2027` | `python app.py` 开发服务器监听地址与端口；`PORTS` 支持逗号/分号分隔多端口（如 `PORTS="2026,2027"`），只设 `PORT` 时仅监听该端口 |
| `DATA_DIR` | `<项目>/data` | 数据、日志、会话存储目录 |
| `STATIC_DIR` | `<项目>/static` | 静态资源与文件中心根目录 |
| `HOMEWORK_MAINTENANCE` | `1` | 作业板维护开关；设为 `0` 恢复作业板 |
| `HOMEWORK_MAINTENANCE_UNTIL` | 空 | 维护页展示的预计恢复时间（纯文本） |
| `HOMEWORK_REQUIRE_LOGIN` | `0` | 恢复作业板后是否要求登录才能访问 |
| `DEFAULT_STUDENT_PASSWORD` | `0000` | 未设置自定义密码时的初始密码（兼容旧行为） |
| `AI_SYSTEM_SEE_PASSWORD_HASH` | 空 | 公共提示词 / 预设问答的“查看密码”哈希 |
| `AI_SYSTEM_EDIT_PASSWORD_HASH` | 空 | 公共提示词 / 预设问答的“编辑密码”哈希 |
| `HOMEWORK_CLEAR_PASSWORD_HASH` | 空 | “清空全部作业”密码哈希（作业板恢复后才使用） |
| `TRUSTED_PROXIES` | 空 | 信任的反向代理 IP/CIDR（逗号分隔）；为空时不信任任何 `X-Forwarded-For` |
| `ADMIN_IPS` | 空 | 额外管理员 IP/CIDR（与 `data/ips.json` 的 `admin_ips` 合并） |
| `ADMIN_ACCOUNTS` | `90250404,90250400` | 本地配置的管理员学号（逗号/分号分隔）；可在 `config.py` 中设置同名项，环境变量优先 |
| `SESSION_COOKIE_SECURE` | `0` | 全站 HTTPS 时设为 `1` |
| `SESSION_DAYS` | `7` | 登录有效期（天） |
| `MAX_UPLOAD_BYTES` | 1610612736（1.5 GB） | 单文件上限 |
| `MONTHLY_UPLOAD_QUOTA_BYTES` | 2147483648（2 GB） | 每个学生每月上传配额 |
| `UPLOAD_SUBDIR` | `uploads` | 新上传文件在 `static/` 下的根目录 |
| `AI_PUBLIC_RATE_MAX` / `AI_PUBLIC_RATE_WINDOW` | 20 次 / 300 秒 | 元旦 AI 接口按 IP 限流 |
| `SOLVE_RATE_MAX` / `SOLVE_RATE_WINDOW` | 10 次 / 300 秒 | 题目解析按学号限流 |
| `NOTICE_WRITE_MAX` / `NOTICE_WRITE_WINDOW` | 20 次 / 600 秒 | 公告写操作按 IP 限流 |
| `AI_CHAT_PRIVATE_MAX` / `AI_CHAT_PRIVATE_WINDOW` | 3 次 / 60 秒 | 私人 AI 对话频率 |
| `AI_CHAT_PUBLIC_MAX` / `AI_CHAT_PUBLIC_WINDOW` | 1 次 / 120 秒 | 公共聊天非 `@ai` 消息频率 |
| `AI_CHAT_PUBLIC_AI_MAX` / `AI_CHAT_PUBLIC_AI_WINDOW` | 3 次 / 60 秒 | 公共聊天 `@ai` 消息频率 |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_WINDOW_SECONDS` / `LOGIN_LOCKOUT_SECONDS` | 5 / 900 / 600 | 登录失败限流（IP+学号维度） |
| `LOGIN_IP_MAX_ATTEMPTS` / `LOGIN_IP_WINDOW_SECONDS` / `LOGIN_IP_LOCKOUT_SECONDS` | 30 / 900 / 900 | 登录失败限流（IP 维度） |
| `AI_VERIFY_MAX_ATTEMPTS` / `AI_VERIFY_WINDOW_SECONDS` / `AI_VERIFY_LOCKOUT_SECONDS` | 5 / 600 / 600 | AI 设置查看/编辑密码验证限流 |
| `AI_VIEW_TTL_SECONDS` / `AI_EDIT_TTL_SECONDS` | 1800 / 1800 | 查看/编辑验证有效期（秒） |
| `TRUSTED_PROXIES` 等其余项 | 见 `homeworkboard/config.py` | 多数字段均可通过同名环境变量覆盖 |

### 密码哈希

`config.py` / 环境变量中只保存哈希；生成方式：

```powershell
python manage.py hash-password
# 输入密码后输出 scrypt:... 哈希，填入 AI_SYSTEM_SEE_PASSWORD_HASH 等
```

本项目本地 `config.py`（不提交）中已放入原有 AI 查看/编辑/清空密码对应的哈希，因此现有密码继续可用。克隆到新环境后，如不配置这些哈希，AI 设置中的密码验证功能默认关闭（安全优先）。

### AI 服务

AI 对话、题目解析与元旦游戏需要环境变量 `DASHSCOPE_API_KEY`（DashScope 兼容 OpenAI 接口）。未配置时相关接口会返回友好的“AI 服务暂时不可用”，不会泄露内部错误。

## 目录结构

```text
.
├── app.py                      # 极简入口：create_app() + 开发服务器
├── manage.py                   # 管理 CLI：hash-password / reset-password / check ...
├── config.py                   # 本地机密覆盖（git 忽略；现有部署使用）
├── config.example.py           # 配置示例
├── requirements.txt
├── homeworkboard/              # 应用核心包
│   ├── __init__.py             # create_app 工厂
│   ├── config.py               # Config 类、环境变量默认值
│   ├── sessions.py             # 服务端文件会话（Cookie 只保存签名后的随机 sid）
│   ├── security.py             # 密码哈希/校验、CSRF、限流、会话、客户端 IP
│   ├── storage.py              # 原子 JSON/文本存储与日志追加
│   ├── sanitize.py             # 富文本白名单净化（防存储型 XSS）
│   ├── web.py                  # 蓝图注册、访问守卫、错误页、安全响应头
│   ├── blueprints/             # 路由层（按业务域）
│   │   ├── main.py             # 首页、工具、新闻、favicon、healthz
│   │   ├── auth.py             # 登录/退出/密码设置
│   │   ├── fun.py              # /902504 功能中心、内容提交、上传
│   │   ├── ai.py               # AI 聊天、AI 设置
│   │   ├── solve.py            # 题目解析页面与 SSE API
│   │   ├── files.py            # 文件中心、预览、原始内容、下载
│   │   ├── notice.py           # 公告页与 JSON API
│   │   ├── homework.py         # 作业板（维护开关 + 可恢复的完整旧功能）
│   │   ├── admin.py            # 管理员后台 /902504/admin
│   │   └── games.py            # 元旦游戏页面与 AI 接口
│   └── services/               # 业务逻辑与持久化
│       ├── auth.py             # 学生目录、登录认证、改密/重置
│       ├── files.py            # 路径安全、文件列表、预览分类、上传
│       ├── homework.py         # 作业/标签/科目/常用词
│       ├── fun.py              # 内容提交与删除权限
│       ├── notices.py          # 公告校验与净化
│       ├── ai.py               # 对话历史、提示词、问答、模型调用
│       ├── games.py            # 猜词/传话/评分
│       ├── solve.py            # OCR + 答案解析 SSE
│       ├── news.py             # 新华网新闻抓取与缓存
│       ├── admin.py            # 管理员账号（config + data/admins.json）
│       ├── settings.py         # 后台可编辑设置（data/settings.json）
│       ├── audit.py            # 操作/登录/提示词/上传日志
│       └── access.py           # IP 封禁、公告编辑限制、管理员判定
├── templates/                  # Jinja 模板；除 base.html 外均继承统一布局
│   ├── base.html               # 统一页头/导航/页脚/Flash/CSRF meta
│   ├── home.html               # 主页
│   ├── file/index.html, preview.html
│   ├── admin/index.html        # 管理员后台页面
│   ├── fun/…                   # 登录/功能中心/AI/题目解析等
│   ├── new-year/…              # 元旦页面
│   └── homework*.html, …       # 作业板旧页面（维护期间仍可恢复）
├── static/
│   ├── css/basic.css, app.css  # 全站基础 + 通用组件
│   ├── js/app.js               # 公共导航交互与 CSRF 帮助函数
│   ├── js/homework.js          # 作业板（恢复后使用）
│   ├── js/fun_homework.js, css/fun_homework.css
│   ├── js/marked.min.js        # AI 聊天 Markdown 渲染
│   ├── file/                   # 班级资料（原有）
│   ├── uploads/                # 新上传文件（运行时创建）
│   ├── 课表/                    # 原课表图片（登录后可访问）
│   └── 202510/                 # 原静态页面（登录后可访问）
├── tests/                      # unittest 测试（137 项）
├── docs/                       # 架构与协作文档
├── legacy/                     # 已归档、不再由应用提供的旧页面/库（见 legacy/README.md）
└── data/                       # 运行数据（git 忽略）：学生、密码哈希、作业、日志、会话……
```

更详细的数据流、路由与安全设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 访问控制与文件中心

公开可访问：`/`、`/home`、`/notice`、`/clock`、`/countdown`、`/class_schedule`、`/image`、`/new-year*`（含 AI 接口，按 IP 限流）、`/902504/auth`、`/healthz`、`/api/news`。

需要登录：

- `/902504` 及全部子路径（由统一守卫拦截；`/902504/debug/students` 已删除）；
- `/file`、`/api/files`、`/files/view/…`、`/files/raw/…`、`/files/download/…`；
- `/api/solve` 旧别名（现在是登录 + CSRF 保护）；
- 匿名 AJAX/JSON 请求返回 401 JSON；页面请求 302 到 `/902504/auth?next=…`，登录后回到原地址。

静态资源：

- 匿名可加载：`static/css/basic.css`、`static/css/app.css`、`static/js/app.js`、`static/favicon.ico`（以及 `/favicon.ico`）。
- **其余整个 `static/` 都需要登录**，包括 `file/`、`uploads/`、`课表/`、`202510/`、`css/fun_homework.css`、`js/*` 等。直接访问 `/static/...` 与通过文件中心预览/下载受到同等保护。
- 文件中心 `/file` 列出整个 `static/`，支持按名称筛选、面包屑、进入子目录、预览与下载。
- 预览支持：图片、PDF、音频、视频、文本/代码/JSON/CSV 等（转义展示）、HTML 源码 + 沙箱预览；`.docx/.pptx` 等格式提示“不支持在线预览”并提供下载。
- HTML/SVG/XML 即使被直接打开也带有 `Content-Security-Policy: sandbox`（无 `allow-scripts`），避免同源脚本执行。
- 路径解析会拒绝 `..`、反斜杠、盘符/ADS、NUL、越界符号链接等；`/file?path=` 与 `/files/...` 使用同一套校验。

上传：

- 仅登录用户可用；文件限制在 `static/uploads/` 下，可在其中指定子目录（如 `docs/`），不能覆盖站点资源或逃出该目录；
- 文件名/目录经过 Unicode 规范化与字符白名单处理，Windows 保留名会自动加前缀；重名自动追加 `_1`、`_2`；
- 单文件上限 1.5 GB，每个学号每月 2 GB 配额（以 `data/logs/upload.log` 统计）；AJAX 显示进度与速度。

管理员：

- **管理员账号**：`ADMIN_ACCOUNTS` 环境变量或本地 `config.py` 中的 `ADMIN_ACCOUNTS`（默认 `90250404`、`90250400`）指定的学号登录后即拥有管理员权限；在管理员页面新增的管理员保存在 `data/admins.json`，立即生效；本地配置的账号不能在页面移除。
- **管理员后台 `/902504/admin`**：仅管理员可访问（未登录跳转登录页，非管理员 403）。导航栏与功能中心会显示“管理后台”入口。后台可：
  - 调整站点设置：站名、标语、维护开关与维护提示时间、登录要求、默认学生密码、默认密码提示开关、单文件上传上限、每月上传配额、AI 对话模型、OCR 模型；保存后立即生效并持久化到 `data/settings.json`；
  - 添加/移除管理员账号（从学生目录选择）；
  - 维护 IP 规则：`banned_ips`（封禁）、`禁止编辑公告`、`admin_ips`（管理员 IP）；
  - 重置指定学生密码并注销其会话；清空公共聊天记录；
  - 查看最近的操作日志与登录日志。
- **管理员账号的丰富权限**：可访问管理后台、删除他人提交、清空公共聊天（`scope=all`）；免密查看/编辑 AI 公共提示词与预设问答（绕过 AI 设置密码门槛）；在公告编辑 IP 受限时仍可发布/编辑公告且不受公告写频率限制。
- **兼容的 IP 管理员**：`data/ips.json` 的 `admin_ips`（IP 或 CIDR）与 `ADMIN_IPS` 环境变量中的 IP 仍视为管理员，可删除他人提交、清空公共聊天和访问管理后台；直连（非反向代理）的本机 `127.0.0.1`/`::1` 默认视为管理员以兼容原行为；一旦请求带有 `X-Forwarded-For`/`X-Real-IP`/`Forwarded` 或配置了 `TRUSTED_PROXIES`，不再自动授予本机管理员。**反向代理部署必须配置 `TRUSTED_PROXIES` 并按需配置 `admin_ips` / `ADMIN_ACCOUNTS`。**

## 安全设计摘要

| 主题 | 实现 |
|---|---|
| 密码存储 | `werkzeug` scrypt 加盐哈希（`pbkdf2` 回退）；旧明文在启动时自动迁移，登录成功时兜底升级。`data/password.json` 不再保存明文。 |
| 登录 | 统一失败文案（不暴露账号是否存在）；按“IP+学号”和“IP”双维度失败限流；安全 `next` 校验防开放重定向；登录后轮换会话 ID 防会话固定。 |
| 会话 | 服务端会话存于 `data/sessions/`；Cookie 只含签名后的随机 `sid`（不含姓名、学号、密码、CSRF token 或 AI 提权标志）；`HttpOnly`、`SameSite=Lax`，可配置 `Secure`；7 天有效。退出/改密/重置会轮换或撤销会话。 |
| CSRF | 每个会话生成随机 token；所有非 GET 请求校验表单 `csrf_token` 或 `X-CSRF-Token`；AJAX 使用 `HB.csrfHeaders()` 统一附加；登录/退出/上传/公告/AI 等全部覆盖。 |
| AI 设置密码 | 仅保存哈希；查看密码与编辑密码分离；验证结果存服务端会话（默认 30 分钟有效），不再把密码写入 Cookie；公共提示词/问答在验证前不会下发到浏览器；验证失败限流；编辑还需通过编辑验证。 |
| 提交/公告 XSS | 存储型富文本经白名单净化（仅安全标签；移除脚本/样式/iframe、`on*` 事件、`javascript:` 链接等）；公告与提交渲染使用净化结果。 |
| AI 聊天 Markdown | 渲染前转义原始 HTML，再通过 `<template>` 惰性解析 + 标签/属性/URL 白名单清理，避免模型或用户输入注入脚本。 |
| IP 可信 | 默认只使用 `REMOTE_ADDR`；只有配置 `TRUSTED_PROXIES` 时才解析 `X-Forwarded-For`（从右向左跳过可信代理），防止伪造 IP 绕过封禁/管理员/公告限制。 |
| 文件 | 见上节：路径穿越防护、上传目录隔离、HTML/SVG 沙箱、下载附件头、`nosniff`、私有缓存。 |
| 其他 | 移除了 `/902504/debug/students`、明文密码打印、旧 `fun_name`/`fun_student_id` Cookie；管理员的 `ai_*_see` Cookie 在退出时清理；错误页不泄露堆栈；安全响应头（`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`、`frame-ancestors 'self'`、HTTPS 下 HSTS）。 |

> **兼容优先的已知取舍**：按你的选择，保留初始/默认密码 `0000`、密码长度 4–16 位与“登录后自助重置为 0000”。这会弱于强制改密策略，请提醒同学登录后修改密码；如日后要收紧，可调整 `homeworkboard/security.py` 的 `validate_new_password`、`DEFAULT_STUDENT_PASSWORD` 与 `auth.password` 路由，并同步修改模板提示。

## 作业板暂停维护与恢复

当前默认 `HOMEWORK_MAINTENANCE = True`：

- 作业板、布置、编辑、删除确认、提交记录、标签、科目、常用词、`api/homework`、`api/subjects`、`api/global_words` 等全部显示维护页（页面 503 / API JSON 503）；仅读取 `data/` 下原数据，不做任何写入。
- 首页/导航保留“作业公告板”入口并显示“维护中”。
- 恢复方式：设置 `HOMEWORK_MAINTENANCE=0`（或本地 `config.py` 中设为 `False`）后重启。恢复后页面与接口路径不变、功能完整（发布确认、快捷布置、编辑、删除、清空、标签、科目/常用词排序等）。
- 如需恢复但仅登录用户可用：同时设置 `HOMEWORK_REQUIRE_LOGIN=1`；此时作业板资源（`js/homework.js`）也不会匿名公开。
- 恢复为公开访问时，`js/homework.js` 会自动加入匿名白名单；其余 `static/` 仍受保护。
- 旧模板 `homework*.html`、`submissions.html`、`label_edit.html`、`subjects.html` 已统一改为继承 `base.html`，无需额外操作。

## 数据兼容与迁移

- 保留原 `data/` 文件名与结构：`students.json`、`submissions.json`、`labels.json`、`subjects.json`、`global_words.json`、`notices.json`、`ips.json`、`chat_history.json`、`public_chat_history.json`、`qa_prompt.json`、`system_prompt.txt`、`public_system_prompt.txt`、`logs/*.log` 等。
- 新增 `data/admins.json`：管理员页面添加的管理员账号；与 `ADMIN_ACCOUNTS` 本地配置合并判定。
- 新增 `data/settings.json`：管理员页面保存的站点设置；启动时在环境变量未显式指定的前提下覆盖默认值。
- 新增 `data/private_prompts.json`：按“姓名_学号”保存每位同学的私人对话提示词；未设置时回退到旧全局 `system_prompt.txt`，因此原有自定义值继续生效。公共提示词与预设问答仍为全局、由查看/编辑密码保护。
- `password.json`：格式仍为 `{学号: 值}`，值由明文迁移为 scrypt 哈希；旧密码继续可用。请勿手工把明文写回该文件（应用在启动/登录时会尝试升级）。
- 日志保留原路径，并新增 `success` 等字段（登录失败也会记录但不含密码）；未捕获异常写入 `data/logs/error.log`（2MB 轮转、保留 3 份）。
- 新上传文件位于 `static/uploads/`；旧 `static/file/` 资料原样保留并可正常浏览。
- `data/secret.json` 未被任何代码使用，属于历史遗留；如不需要可删除或轮换其中内容。
- 迁移前如需备份，请复制整个 `data/` 目录（其中含旧日志/明文备份时请妥善保管）。

## 管理命令

```powershell
python manage.py check                    # 查看启动配置、数据与哈希状态
python manage.py hash-password            # 生成密码哈希（终端输入或管道）
python manage.py migrate-passwords        # 检查/迁移旧明文密码（启动时也会自动迁移）
python manage.py reset-password 90250404  # 将某学号重置为默认密码，并注销其全部会话
```

## 测试

```powershell
python -m unittest discover -s tests -t . -v
```

共 137 项，覆盖：

- 公共页面/维护页/错误页与统一布局、公共资源白名单；
- 登录、默认/旧/哈希密码迁移、限流、会话 Cookie 无 PII、退出/改密/重置使旧会话失效、开放重定向防护；
- CSRF 对登录、资料提交、AI 设置/聊天、上传、公告、作业接口的覆盖；
- 静态文件匿名阻断、登录后可访问、路径穿越、预览类型、HTML/SVG 沙箱、下载头、上传目录隔离/重名/配额/大小限制；
- AI 设置查看/编辑双密码与限流、提示词/问答不下发未授权内容、AI 聊天流式/非流式/错误/频率/清空权限；
- 题目解析 SSE、元旦 AI 接口限流与 CSRF；
- 公告/内容提交的 XSS 净化、IP 封禁与 `X-Forwarded-For` 防伪造；
- 作业板维护 503 且数据不变，以及恢复后发布/编辑/删除/清空/标签/科目流程；
- 管理员账号配置与端口解析、管理员后台权限与各项操作（设置即时生效/持久化/校验、管理员增删、IP 规则、重置密码、清空公共聊天）、管理员权限旁路与普通用户隔离。

测试使用临时 `DATA_DIR` 与临时 `STATIC_DIR`，不会改动真实 `data/` 或 `static/`。

## 部署建议

1. 生产环境保持 `FLASK_DEBUG=0`；使用 WSGI 服务器（Linux 可用 gunicorn，Windows 可用 waitress/gevent 等）加载 `app:app` 或 `homeworkboard:create_app()`。
2. 反向代理（Nginx/Caddy 等）必须设置 `TRUSTED_PROXIES` 为代理地址/CIDR；配置 `ADMIN_IPS` 或 `data/ips.json` 的 `admin_ips`；HTTPS 下设置 `SESSION_COOKIE_SECURE=1`。
3. 为 `SECRET_KEY` 配置固定强随机值（或保留自动生成的 `data/.secret_key` 并限制文件权限）。
4. 当前存储为 JSON 文件 + 进程内限流，适合单进程部署；若改用多 worker，请将限流/会话/数据迁移到共享存储（如 Redis/SQLite）后再启用。
5. 全站传输与上传大小较大时，请同步调整反向代理的 `client_max_body_size` 与超时；开发服务器不适合公网大文件上传。
6. 建议每天备份 `data/` 目录；其中 `sessions/` 可随备份恢复，也可随时清空（会使所有用户重新登录）。
7. AI 服务需要出网访问 DashScope；新闻接口需要访问 `news.cn`，失败时会自动隐藏新闻区块，不影响其他页面。
8. 上线后建议立刻修改默认密码为强密码（即使当前策略兼容 0000）。

### 反向代理与 `TRUSTED_PROXIES`

`TRUSTED_PROXIES` 是**直接连接 Flask 的反向代理地址/IP 段**（逗号分隔，支持 CIDR），不是访客的地址。

- **没有反向代理**（浏览器/客户端直接访问 `python app.py`）：保持为空。此时所有 `X-Forwarded-For`、`X-Real-IP` 等请求头都会被忽略，客户端 IP 只取 `REMOTE_ADDR`，最安全。
- **Nginx/Caddy 与 Flask 同机**：通常填 `127.0.0.1,::1`（IPv4 与 IPv6 回环都写上）。
- **代理在另一台机器**：填那台代理的固定 IP，如 `192.168.1.10` 或 `192.168.1.10/32`。
- **Docker/NAT/多层代理**：填 Flask 实际看到的“上一跳”地址（Docker 网桥网关或代理容器 IP）。建议只信任代理的具体 IP；若使用网段，先确认该网段里没有不可信主机。
- **Cloudflare 等多层代理**：让 Nginx 用 `real_ip` 模块把真实客户端地址恢复后再转发，或把 Nginx 与所有会追加 `X-Forwarded-For` 的上游代理地址都加入 `TRUSTED_PROXIES`。不要为了省事填 `0.0.0.0/0` 或 `::/0`，那会让任何客户端都能伪造 IP。

配置方式（二选一，环境变量优先）：

```powershell
# 方式 A：临时环境变量（当前终端）
$env:TRUSTED_PROXIES = "127.0.0.1,::1"
python app.py

# 方式 B：写入本地 config.py（不提交），然后重启应用
# class Config(BaseConfig):
#     TRUSTED_PROXIES = "127.0.0.1,::1"
```

Linux/WSGI 同理：`TRUSTED_PROXIES=127.0.0.1,::1 gunicorn -w 1 -b 127.0.0.1:2026 'app:app'`。

Nginx 示例（重点是让代理正确设置/追加转发头）：

```nginx
server {
    listen 443 ssl;
    server_name example.com;

    client_max_body_size 1600m;   # 允许大文件上传（按需调整）

    location / {
        proxy_pass http://127.0.0.1:2026;
        proxy_set_header Host $host;
        # 如果本机还有更上游的可信代理，可追加；单层 Nginx 用 $remote_addr 亦可
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;

        # AI 流式回复（SSE）需要关闭缓冲并放宽读取超时
        proxy_buffering off;
        proxy_read_timeout 300s;
    }
}
```

验证：

```powershell
python manage.py check
# 应显示：TRUSTED_PROXIES = 127.0.0.1,::1
```

然后通过代理用一台外部设备登录一次，查看 `data/logs/login.log` 的 `ip_address` 是否变成真实客户端 IP；如果仍是 `127.0.0.1` 或 Docker 内网 IP，说明地址填错或代理没有正确传递 `X-Forwarded-For`。`TRUSTED_PROXIES` 为空时，即使客户端伪造该请求头也不会生效。

**管理员权限注意**：配置 `TRUSTED_PROXIES` 后，本机 `127.0.0.1` 不再自动拥有管理员权限（因为真实客户端 IP 已从转发头恢复）。请使用 `ADMIN_ACCOUNTS` 配置管理员学号（默认已含 `90250404`、`90250400`），或把自己的公网/局域网 IP 加入 `data/ips.json` 的 `admin_ips` / 设置 `ADMIN_IPS` 环境变量，例如：

```json
{"banned_ips": [], "禁止编辑公告": [], "admin_ips": ["203.0.113.10"]}
```

HTTPS 部署建议同时设置 `SESSION_COOKIE_SECURE=1`，并在 Nginx 层配置 HSTS（Flask 仅在 `request.is_secure` 时输出 HSTS；本项目未启用 ProxyFix，不依赖 `X-Forwarded-Proto` 判断安全连接）。

## 迁移/重构说明

- 原 3058 行单文件 `app.py` 已拆分为 `homeworkboard/` 包；`app.py` 仅保留入口。
- 原各页面独立样式与重复页头/页脚已统一到 `templates/base.html` + `static/css/app.css`；`static/css/basic.css` 保持主页基础视觉。
- 原重复定义的 `log_input`、未路由的 classroom_game/campus_legend 等死代码已清理或归档到 `legacy/`（见 [legacy/README.md](legacy/README.md)）。
- 未使用的前端库（Bootstrap/jQuery/Font Awesome）与 npm 工具链已归档/移除，项目运行时只需 Python + Flask 依赖。
- 旧 `endpoint` 名称（`homepage`、`fun_index`、`file_browser` 等）已按蓝图重命名；URL 路径与对外行为基本保持兼容，模板/JS 已全部更新。
- 详细的设计约定见 [docs/REFACTOR_CONTRACT.md](docs/REFACTOR_CONTRACT.md)（协作阶段契约）与 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)（最终架构）。

## 许可

见 [LICENSE](LICENSE)。
