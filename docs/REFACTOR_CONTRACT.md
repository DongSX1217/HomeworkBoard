# HomeworkBoard 重构约定（模板 / 前端与后端接口）

> 本文件是重构期间的协作契约，保留作为开发参考。**最终实现细节以 [README](../README.md) 与 [ARCHITECTURE](ARCHITECTURE.md) 为准**；实现阶段的主要差异：会话改为服务端会话（Cookie 只存签名后的随机 sid）、AI 查看/编辑验证改为服务端会话标记、作业板恢复公开时只额外公开 `js/homework.js`、无关的旧游戏/前端库已归档到 `legacy/`。

## 1. 总体目标

- 保留 Flask 框架，后端拆分为 `homeworkboard/` 包（blueprints + services + security），根目录 `app.py` 仍是启动入口。
- 首页风格统一：所有页面继承 `templates/base.html`，共用 `static/css/basic.css` + `static/css/app.css` + `static/js/app.js`（页头、导航、页脚、卡片、按钮、表单、Flash 提示均与主页一致）。
- 作业板整块暂停维护（配置开关 `HOMEWORK_MAINTENANCE`，默认开启）；历史数据与旧模板保留，关闭开关即可恢复。
- `/902504` 及其所有子页面/接口必须登录；登录状态保存在服务端签名的 Flask session 中，不再使用 `fun_name` / `fun_student_id` Cookie。
- 整个 `static/` 目录纳入登录保护（运行时必需的公共资源除外）。文件预览/下载均要求登录。
- 密码改为不可逆哈希存储；登录限流；去掉调试后门与明文密码 Cookie。

## 2. 模板基础约定

### 2.1 base.html

`templates/base.html` 负责：`<head>`、`<meta name="csrf-token">`、页头、主导航、Flash 消息、页脚、`app.js`。

子模板写法：

```jinja
{% extends "base.html" %}
{% block title %}页面名 - {{ site_name }}{% endblock %}
{% block head %}
<style>/* 页面专属样式 */</style>
{% endblock %}
{% block content %}
<!-- 直接写内容；不要再写 <html>/<head>/<body>/<main>/<header>/<footer> -->
{% endblock %}
{% block scripts %}
<script>/* 页面专属脚本 */</script>
{% endblock %}
```

可用块：`title`、`head`、`body_class`、`main_class`、`content`、`scripts`。
base 已渲染 Flash 消息，**页面内不要重复渲染 `get_flashed_messages()`**（会在页面上出现两遍）。
所有 `<form method="post">` 内必须加：

```html
<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
```

AJAX（fetch/XHR）发 POST 时必须带 CSRF 头：

```js
fetch(url, {method: 'POST', headers: HB.csrfHeaders({'Content-Type': 'application/json'}), body: ...})
// 或 XHR: xhr.setRequestHeader('X-CSRF-Token', HB.csrfToken());
```

`base.html` 已加载 `static/js/app.js`，提供 `window.HB.csrfToken()`、`window.HB.csrfHeaders(extra)`、`window.HB.escapeHtml(value)`。

### 2.2 全站上下文（后端注入）

- `site_name` = 人大附中三亚学校高二年级
- `site_tagline` = 本站自2026年10月1日起停止提供原来的班级公告服务。
- `current_user`：登录后为 `{name, student_id}`，否则为 `None`
- `is_admin`：布尔值
- `csrf_token()`：当前 session 的 CSRF token
- `homework_maintenance`：布尔值，作业板是否维护中
- `homework_maintenance_until`：字符串或空

### 2.3 公共资源白名单（匿名可访问）

以下资源在未登录时可直接访问，**公开页面只能引用这些 static 资源、页面内联样式/脚本或外部 CDN**：

- `static/css/basic.css`
- `static/css/app.css`
- `static/js/app.js`
- `static/favicon.ico`

其余 static 文件（`css/bootstrap.min.css`、`js/jquery-*`、`js/marked.min.js`、`fontawesome-free-6.4.0-web/`、`file/`、`课表/`、`uploads/`、`202510/` 等）全部需要登录后才能加载。
因此：
- 公开页面（首页、公告、工具、课表、错误页、维护页、登录页、元旦页面）不要引用 Font Awesome / Bootstrap / jQuery 等受保护资源；用内联 SVG、CSS 或文字符号。元旦页面现有外部 CDN 可保留，但不要新增对 `/static/...` 受保护资源的引用。
- 登录后页面（`/902504/*`、`/file`、作业板恢复后）可正常引用上述受保护资源（因为已登录）。
- 若作业板日后恢复且允许匿名访问，后端会自动把作业板所需资源加入白名单；模板本身无需处理。

### 2.4 视觉规范

- 继续使用 `basic.css` 的页头（蓝色渐变）、导航、页脚与卡片基底；`app.css` 提供 `.page-header`、`.card`、`.card-header`、`.btn`、`.btn-primary`、`.btn-secondary`、`.btn-outline`、`.btn-danger`、`.btn-sm`、`.form-group`、`.form-control`、`.form-hint`、`.form-actions`、`.flash`（由 base 渲染）、`.badge`、`.empty-state`、`.grid`、`.grid-2`、`.grid-3`、`.link-card`、`.file-*`、`.breadcrumb`、`.callout`、`.table` 等通用类。
- 主色 `#1a5fb4` / `#2d7bc9`；浅底 `#f5f5f5`；白卡片 12px 圆角 + 轻阴影。
- 页面标题放在 `.page-header` 或使用 `.page-title`。正文建议用 `card` 包裹。移动端在 768px 以下可用。
- 保留各页面原有功能与交互；视觉向主页靠拢，可略作调整。全屏类页面（时钟、倒计时、游戏）放在统一页头/页脚之内，保留原有主要玩法/数据展示。

## 3. 路由 / endpoint 对照（新蓝图名）

旧的 `url_for('homepage')`、`url_for('fun_index')` 等一律按下表更新。URL 路径基本保持兼容。

| 页面/接口 | 新 endpoint | URL | 登录 |
|---|---|---|---|
| 首页 | `main.homepage` | `/`, `/home` | 否 |
| 新闻 API | `main.get_news` | `/api/news` | 否 |
| favicon | `main.favicon` | `/favicon.ico` | 否 |
| 时钟 | `main.clock_page` | `/clock` | 否 |
| 倒计时 | `main.countdown_page` | `/countdown` | 否 |
| 标准课表 | `main.class_schedule_page` | `/class_schedule` | 否 |
| 临时课表 | `main.image_page` | `/image` | 否 |
| 公告页 | `notice.page` | `/notice` | 否 |
| 公告 API | `notice.api` | `/notice/api` | 否 |
| 文件中心 | `files.browser` | `/file` | **是** |
| 文件列表 API | `files.api_list` | `/api/files` | **是** |
| 文件预览页 | `files.preview`（`?path=` 或路径参数，模板用上下文） | `/files/view/<path>` | **是** |
| 原始内容 | `files.raw` | `/files/raw/<path>` | **是** |
| 下载 | `files.download` | `/files/download/<path>` | **是** |
| 登录 | `auth.login` | `/902504/auth` | 否 |
| 退出 | `auth.logout` | `/902504/logout`（POST） | 是（未登录会跳登录） |
| 密码设置 | `auth.password` | `/902504/password` | **是** |
| 功能中心 | `fun.index` | `/902504` | **是** |
| 内容提交 | `fun.submit` | `/902504/submit` | **是** |
| 查看提交 | `fun.view` | `/902504/view` | **是** |
| 删除提交 | `fun.delete_input` | `/902504/delete_input`（POST） | **是** |
| 文件上传 | `fun.upload` | `/902504/upload` | **是** |
| AI 聊天 | `ai.chat` | `/902504/ai-chat`（`?type=private|public`） | **是** |
| AI 设置 | `ai.settings` | `/902504/ai-settings` | **是** |
| 题目解析页 | `solve.page` | `/902504/solve` | **是** |
| 题目解析 API（新） | `solve.api` | `/902504/api/solve`（POST） | **是** |
| 题目解析 API（旧别名） | `solve.api_legacy` | `/api/solve`（POST） | **是** |
| 作业板 | `homework.board` | `/homework` | 维护中 |
| 作业板 API | `homework.api_board` | `/api/homework` | 维护中 |
| 学科 API | `homework.api_subjects` | `/api/subjects` | 维护中 |
| 布置作业 | `homework.publish` | `/homework/publish` | 维护中 |
| 编辑作业 | `homework.edit` | `/homework/edit/<int:homework_id>` | 维护中 |
| 删除作业 | `homework.delete` | `/homework/delete/<int:homework_id>`（POST） | 维护中 |
| 删除确认 | `homework.delete_confirm` | `/homework/delete_confirm/<int:homework_id>` | 维护中 |
| 清空作业 | `homework.clear_all` | `/homework/clear/all`（POST） | 维护中 |
| 提交记录 | `homework.submissions` | `/submissions` | 维护中 |
| 标签管理 | `homework.edit_labels` | `/label/edit` | 维护中 |
| 科目/常用词 | `homework.subjects` | `/subjects` | 维护中 |
| 常用词 API | `homework.api_global_words` | `/api/global_words` | 维护中 |
| 元旦首页 | `games.index` | `/new-year`, `/new-year/`, `/new-year/index` | 否 |
| 你比划我猜 | `games.charades` | `/new-year/charades` | 否 |
| 无声传话 | `games.whisper` | `/new-year/whisper-game` | 否 |
| AI 猜词 API | `games.ai_words` | `/new-year/api/ai-words`（GET） | 否 |
| 清空猜词缓存 | `games.clear_ai_words` | `/new-year/api/clear-ai-words`（POST，需 CSRF） | 否 |
| AI 传话 API | `games.ai_sentences` | `/new-year/api/ai-sentences`（GET） | 否 |
| 清空传话缓存 | `games.clear_ai_sentences` | `/new-year/api/clear-ai-sentences`（POST，需 CSRF） | 否 |
| AI 传话评分 | `games.ai_check` | `/new-year/api/ai-check`（POST，需 CSRF） | 否 |

说明：
- `auth.login` 支持 `?next=/...`，表单需提交隐藏字段 `name="next" value="{{ next_url or '' }}"`。登录成功后后端校验 `next` 必须是站内路径。
- `/902504` 下所有路径由后端统一拦截未登录请求；页面请求 302 到登录页，AJAX/JSON 请求返回 401 JSON。
- 作业板处于维护状态时，上表所有 `homework.*` 页面显示统一维护页（HTTP 503），API 返回 JSON 503。旧模板保留，关闭 `HOMEWORK_MAINTENANCE` 即可恢复。
- 旧 `/homework` 等 URL 路径保持不变，仅 `url_for` endpoint 名称变化。
- 旧 `/902504/debug/students` 已删除（404）。

## 4. 各模板上下文与交互约定

### 4.0 首页 `home.html`
继承 base。内容保留原主页的“网站公告/快速链接/重要声明”等信息，并把说明更新为当前状态：
- 作业公告板暂停维护（可保留入口，指向 `homework.board`，并标注维护中）。
- 文件资料与班级空间需要登录后访问（链接 `files.browser` / `auth.login`）。
- 原 `新闻` 区块仍通过 `fetch('/api/news')` 展示（可保留，失败隐藏）。
- 原“竖屏导航折叠”脚本已由 `app.js` 接管，不需要重复。只保留新闻 JS。
- 原静默注释掉的欢迎段落、旧公告文字等可精简，但不要编造新的不实信息。

### 4.1 公告 `notice.html`
- 继承 base；保留：分类筛选、排序（日期倒序/正序）、发布公告、编辑公告、按分类分组、加载失败提示、编辑弹窗。
- 公告数据来自 `GET /notice/api?action=get`，返回 JSON 数组（`id,title,cat,author,content,date`；后端已做 HTML 安全净化）。
- 发布/编辑：`POST /notice/api?action=add|edit`，JSON。**必须带 `X-CSRF-Token` 头**。
- 后端会校验字段、生成/保持 id 与 date；前端仍可提交旧结构。
- 渲染公告内容可用 `innerHTML`（后端已净化），但要保留换行。其它字段用 `textContent`。
- 空列表、无公告、失败状态都要有；按钮 `发布新公告` 需在页面上清晰可见。
- 样式用 app.css 的 card/btn/form/表格或自定义内联样式，与主页统一。

### 4.2 文件中心 `file/index.html`
登录后可访问。后端直接渲染上下文，无需前端拉取列表：
- `items`：目录项 `{type:'directory', name, rel_path, url, item_count}`；文件项 `{type:'file', name, rel_path, size, size_display, modified, ext, is_previewable, preview_url, download_url, raw_url}`
- `breadcrumbs`：`[{name, url}]`，根为“全部文件”；最后一项为当前目录（可为 `url: null`）
- `parent_url`：上级目录 URL 或 `None`
- `current_rel`：当前相对 static 的路径（根为 `''`）
- `file_count`、`directory_count`：当前目录统计
- 根目录可显示“整个 static 目录”的说明；`/file?path=xxx` 是目录 URL 约定。
- 页面包含：标题/说明、面包屑、目录统计、搜索框（前端按名称筛选）、文件列表（名称、大小、修改时间、类型图标文字）、目录点击进入、文件“预览”（`preview_url`，新窗口或当前页均可，建议 `target="_blank"`）与“下载”（`download_url`）。不可预览文件仍显示预览按钮但可标注“下载查看”，或仅显示下载；后端 `is_previewable` 会给出。
- 空目录显示空状态；顶部可提示“此区域内容需登录后访问，请勿外传”。
- 使用 `static/css/app.css` 中的 `.breadcrumb`、`.file-list`、`.file-row`、`.file-icon`、`.file-name`、`.file-row-actions` 等，视觉与主页统一。

### 4.3 文件预览页 `file/preview.html`（新文件）
上下文：
- `file_name`, `rel_path`, `file_ext`, `mime_type`, `size_display`, `modified`
- `preview_kind`：`image` / `pdf` / `text` / `audio` / `video` / `html` / `none`
- `raw_url`（内联原始内容）、`download_url`、`parent_url`、`breadcrumbs`
- `text_content`：仅 `text`/`html`（源码预览）时有值
- 展示规则：
  - `image`：`<img src="{{ raw_url }}" alt="{{ file_name }}">`（自适应，限制最大高度）
  - `pdf`：`<iframe src="{{ raw_url }}" ...></iframe>` 或 `<object>`
  - `text`：`<pre class="code-block">{{ text_content }}</pre>`（Jinja 自动转义）
  - `html`：默认显示源码 `<pre>`，另提供“在新窗口以沙箱方式打开”的链接到 `raw_url`（后端已设 CSP sandbox，且没有 `allow-scripts`）；用 `<iframe sandbox src="{{ raw_url }}">` 也可。
  - `audio`/`video`：对应 `<audio controls src>`/`<video controls src>`。
  - `none`：提示“此格式暂不支持在线预览，请下载后查看”，并给下载按钮。
- 顶部有面包屑或“返回文件列表”，标题为文件名，展示大小/修改时间/类型，提供下载按钮。

### 4.4 登录 `fun/auth.html`
- 继承 base（使用 `main_class` 居中/窄栏或自定义 `.auth-wrap`）。
- 表单字段：`name`、`student_id`、`password`、隐藏 `next`（`{{ next_url or '' }}`）+ `csrf_token`。
- 预填 `name`、`student_id`（失败回显）；**绝不回显密码**。
- 说明：首次登录/未设置密码默认密码为 `0000`（从 `default_password_hint` 上下文读取，如后端提供；未提供则写“初始密码请咨询管理员”）。保留“登录后可在密码设置中修改”。
- 登录成功后回到 `next` 或功能中心。
- 视觉与主页统一；不使用 Font Awesome 等受保护资源。

### 4.5 密码设置 `fun/password.html`
- 继承 base，登录后页面。显示当前用户。
- 表单 1（`action=set_password`）：`current_password`、`new_password`、`confirm_password` + CSRF。规则提示：4–16 位（兼容旧规则）。
- 表单 2（`action=reset_password`）：提示“重置后恢复默认密码 0000”，带 `onsubmit="return confirm(...)"` + CSRF。保留该自助重置功能（用户选择兼容优先）。
- 提示密码将使用不可逆哈希保存；不要在前端或日志泄露密码。

### 4.6 功能中心 `fun/index.html`
- 继承 base，登录后页面；显示欢迎语 + 当前用户。
- 入口卡片（`.link-card` 或自定义卡片，与主页风格一致）：内容提交 `fun.submit`、查看内容 `fun.view`、文件上传 `fun.upload`、文件中心 `files.browser`、题目解析 `solve.page`、AI 聊天 `ai.chat`、AI 设置 `ai.settings`、密码设置 `auth.password`、返回主页 `main.homepage`、退出登录（POST 表单到 `auth.logout`，带 CSRF）。
- 保留原首页弹窗使用声明（可简化为页面内的提示卡片或保留弹窗；如保留需使用 `escape`/`textContent` 安全实现）。不要引用受保护资源做图标（已登录可用 Font Awesome，但如果样式加载失败也不影响使用）。建议用文字/emoji 图标。
- 功能说明可精简，但与实际功能一致。

### 4.7 内容提交 `fun/submit.html`
- 继承 base。表单 POST 到 `fun.submit`，字段 `content`（最多 1600 字）、`anonymous`（checkbox），CSRF，字符计数。
- 保留匿名说明与法律法规提示。HTML 支持说明：可以继续使用 `<b> <i> <u> <br> <img>` 等安全标签（后端会净化）；提示“仅支持安全标签，脚本/样式/事件属性会被移除”。不要鼓励粘贴任意 HTML。
- 提交后 flash + 跳转查看页。

### 4.8 查看内容 `fun/view.html`
- 继承 base。上下文 `inputs`: `{name, timestamp, content, content_html, anonymous, can_delete}`。
- 内容渲染用 `{{ input.content_html | safe }}`（后端已净化）。
- 仅当 `input.can_delete` 时显示删除按钮；删除表单 POST 到 `fun.delete_input`，隐藏 `timestamp`、`content`（原始内容）、CSRF，带确认。管理员可删任意条目，普通用户只能删自己的。
- 空状态；顶部有提交新内容/返回功能中心入口；提示匿名仅隐藏前端姓名。
- 样式用 card 列表 + app.css，与主页统一。

### 4.9 文件上传 `upload.html`
- 继承 base（登录后）。上下文字段：`max_upload_mb`（1536）、`upload_base`（`static/uploads`）。
- 表单 POST 到 `fun.upload`，enctype multipart，字段：`upload_path`（可选子目录，位于 `static/uploads/` 下，如 `docs/`）、`file`，CSRF。
- 保留上传进度条、文件信息、大小检查（读取 `max_upload_mb`）、按钮禁用、速度显示。
- 提交方式：优先 XHR/fetch AJAX，带 `X-Requested-With: XMLHttpRequest` 和 `X-CSRF-Token` 头。后端 AJAX 返回 JSON `{success, message, filename?, path?, url?}`（失败也可能 4xx JSON）；成功后可提示并刷新/重置。若收到 401（会话过期）提示重新登录。普通表单提交时后端会 flash + 重定向（作为无 JS 回退）。
- 提示：只允许上传到 `static/uploads/` 下；上传后可在文件中心 `/file` 预览/下载（需登录）。

### 4.10 AI 聊天 `fun/ai_chat.html`
- 继承 base（登录后）。保留私人/公共对话切换、发送、清空历史、消息展示、流式输出、自动滚动、Markdown 渲染（`marked.min.js` 可用，受保护资源，已登录）。
- 上下文：`chat_history` 列表（`role`、`content`、`timestamp`，公共对话还含 `name`、`user_identifier`）、`chat_type`、`name`、`student_id`、`is_admin`。
- 发送：POST 到 `url_for('ai.chat', type=chat_type)`（URL 带 `?type=`），表单字段 `action=send_message`、`message`、`chat_type`。AJAX 必须带 `X-Requested-With: XMLHttpRequest` 与 CSRF 头。
  - 私人对话或公共对话以 `@ai` 开头：返回流式 SSE（`text/event-stream`），每块 `data: {"content":"..."}\n\n`，结束 `data: [DONE]\n\n`；错误可能返回 `data: {"error":"..."}`。若 HTTP 401（未登录）或 429（限流）或 403（CSRF），响应为 JSON，需读取 `error`/`message` 并提示，不要显示原始 HTML。
  - 公共对话非 `@ai`：返回 JSON `{ok:true, message, refresh:true}`，应把消息加入列表并刷新/重新拉取；或直接 `location.reload()`。
- 清空：form POST `action=clear_history` + `chat_type` + CSRF。公共对话默认只清空“我发送的消息”；管理员额外显示“清空全部公共消息”并提交 `scope=all`。提交后重定向。
- 频率提示：私人对话每分钟最多 3 条；公共对话非 AI 消息每 2 分钟最多 1 条；以 JSON 429 的 `error` 文案展示。
- **XSS**：AI 与用户内容 Markdown 渲染前必须安全处理：先转义原始 HTML（`HB.escapeHtml`），再用 `marked.parse`，或使用 DOMParser 清除 `script/style/iframe/on*` 属性与非 http(s)/mailto 的链接。避免直接 `innerHTML = content` 渲染未转义内容。旧模板中的 `marked` 配置、消息渲染函数可参考后重写。
- 保留 `marked.min.js` 引用 `/static/js/marked.min.js`、可选 Font Awesome。

### 4.11 AI 设置 `fun/ai_settings.html`
- 继承 base（登录后）。上下文：`private_prompt`、`public_prompt`、`qa_list`、`private_count`、`public_count`、`public_prompt_visible`、`qa_visible`、`edit_visible`、`verify_ttl_minutes`、`name`、`student_id`、`is_admin`。
- 功能：
  - 私人提示词：查看/编辑/重置（表单 `action=update_prompt` / `reset_prompt`，`prompt_type=private`，`system_prompt`）。
  - 公共提示词：未验证查看密码时只显示验证表单（`action=verify_password`、`target=public_prompt`、`password`）；`public_prompt_visible` 为真时显示内容与编辑/重置表单（`prompt_type=public`）。公共内容编辑/重置还需编辑验证（`edit_visible`）；未验证时提示先完成“编辑验证”，隐藏/禁用保存按钮。
  - 预设问答：未验证查看密码时显示验证表单（`target=qa`）；`qa_visible` 为真时显示问答列表、添加表单（`action=add_qa`，`qa_question`、`qa_answer`）、删除表单（`action=delete_qa`，`qa_id`）。添加/删除还需 `edit_visible`。
  - 编辑验证：`action=verify_edit_password`、`edit_password`。成功后 `edit_visible=true`（有效期见 `verify_ttl_minutes`）。显示当前状态（已验证/未验证）并可重新验证。
  - 聊天历史：显示私人/公共消息数；清空私人历史（`action=clear_my_history`、`history_type=private`）；清空我的公共消息（`history_type=public`）；管理员额外显示清空全部公共消息（`history_type=public`、`scope=all`，带确认）。
  - 所有 POST 表单带 CSRF。密码输入框 `autocomplete="off"` / `current-password` 合理设置，不回显。
  - 旧的“编辑密码弹窗 + 隐藏字段”逻辑可整体移除，改为页面内表单；不要引用 `show_edit_password_prompt` 等旧 Cookie。
- 验证失败由后端 flash；页面不要单独渲染 flash。

### 4.12 题目解析 `fun/homework.html`
- 继承 base（登录后）。保留图片拖拽/粘贴/压缩、文字输入、SSE 步骤遮罩、结果与 OCR 展示、复制。
- 接口改为 `{{ url_for('solve.api') }}`（即 `/902504/api/solve`）；fetch POST 带 `X-CSRF-Token` 头；处理 401/413/429 JSON 错误（读取 `error`/`message`）。
- 页面专属 CSS 可继续使用 `static/css/fun_homework.css`（受保护资源，已登录）或在模板内调整；需与主页视觉协调（放在统一页头页脚内，主色可为蓝色）。
- `static/js/fun_homework.js` 需更新接口路径与 CSRF 头（可改 JS，写作用域包含该文件）。

### 4.13 元旦页面 `new-year/*.html`
- 继承 base；保留原有游戏功能（你比划我猜、无声传话）、动效、AI 生成词语/句子、评分、清空缓存。
- 通过 `url_for('games.xxx')` 引用接口/页面；接口：
  - `games.ai_words`、`games.ai_sentences`：GET；可能返回 429 JSON `{error}`，前端要提示并允许重试。
  - `games.clear_ai_words`、`games.clear_ai_sentences`：POST，**带 CSRF 头**。
  - `games.ai_check`：POST JSON（`original`、`final`），**带 CSRF 头**并 `Content-Type: application/json`。
- 现有外部 Font Awesome CDN 可保留；页面内联样式里以本身份为主，需避免与 `base.html` 的 header/nav/footer 样式冲突（建议给游戏区域加专属 wrapper 类，避免直接给 `body`/`header`/`footer` 写全局样式）。
- 首页 `new-year/index.html` 的“游戏入口按钮”和清空缓存逻辑保留；与主页风格统一（卡片、圆角、蓝色系或适度节日色均可）。
- 修复明显的 XSS 风险：AI 返回的词语/句子若用 `innerHTML` 插入，必须转义（`textContent` 或 `HB.escapeHtml`）。注意有的地方需要在词中显示换行/样式，至少对 `<`、`>`、`&` 做转义。
- 移动端可用；页面较长时正常滚动。

### 4.14 作业板相关模板（维护中，但需保留可恢复）
涉及：`homework.html`、`homework_publish.html`、`homework_edit.html`、`homework_delete.html`、`submissions.html`、`label_edit.html`、`subjects.html`。
- 全部改为继承 base，统一主页风格。关闭 `HOMEWORK_MAINTENANCE` 后应可用。
- endpoint 更新见第 3 节；所有 POST 表单加 CSRF；现有 JS/AJAX POST 请求（如 `homework.js` 的快捷布置、清空作业、标签/科目页内 fetch）需加 CSRF 头并从 `<meta name="csrf-token">` 或 `{{ csrf_token() }}` 取值。
- 保留原有功能：作业展示/刷新/字体/全屏/编辑/删除、发布确认、清空作业、标签管理、科目顺序与常用词管理。
- 页面内不要重复 flash 渲染。
- 维护状态下这些模板不会展示，但仍应保持语法正确、引用有效。若时间有限，优先保证继承 base 与 endpoint/CSRF 正确，不需要重写业务 JS 逻辑。

### 4.15 错误页 `error.html` 与维护页 `maintenance.html`（新文件）
- 均继承 base。错误页上下文：`code`、`title`、`message`；提供返回首页/返回上一页按钮。不要输出 traceback 或异常细节。
- 维护页：页面标题“作业公告板暂停维护”，说明历史作业数据已保留，暂停期间不可查看/发布/修改；恢复时间可显示 `homework_maintenance_until`（若非空）；提供首页、公告、文件中心（登录后）链接。风格与主页统一。不要出现死链或旧 endpoint。

### 4.16 其他
- `clock.html`、`countdown.html`、`class_schedule.html`、`image.html`：继承 base；保留功能（时钟绘制、倒计时设置保存到 Cookie、课表展示）。原页面 `class_schedule`/`image` 中图片被注释且 JS 访问不存在的图片会报错，请修复（无图时显示“暂无”，不要报错；可提示课表图片已纳入登录保护，可登录后在文件中心查看 `/static/课表/...`）。页面内原有 `body` 背景改为在内容卡片中呈现，不覆盖全站页头页脚。
- 原 `classroom_game.html`、`campus_legend/`、`static/css/classroom_game.css`、`static/js/classroom_game.js`、`static/campus_legend/`：无对应路由，属于未完成/孤立页面，lead 将统一归档到 `legacy/`，模板同学无需处理。
- `templates/home.html` 原有 `news-section` 新闻异步逻辑保留；其它页面如无特别需求不必加载新闻。

## 5. 分工与写作用域

- **lead**：后端 `homeworkboard/`、`app.py`、`config*.py`、`manage.py`、`tests/`、`docs/`、归档 `legacy/`、README、requirements。
- **ui-core**：`templates/base.html`、`templates/home.html`、`templates/notice.html`、`templates/error.html`、`templates/maintenance.html`、`templates/clock.html`、`templates/countdown.html`、`templates/class_schedule.html`、`templates/image.html`、`templates/file/`、`templates/fun/auth.html`、`templates/fun/password.html`、`templates/fun/index.html`、`templates/fun/submit.html`、`templates/fun/view.html`、`templates/upload.html`、`static/css/app.css`、`static/css/basic.css`（如需微调）、`static/js/app.js`。
- **ui-ai**：`templates/fun/homework.html`、`templates/fun/ai_chat.html`、`templates/fun/ai_settings.html`、`static/js/fun_homework.js`、`static/css/fun_homework.css`（如需）。
- **ui-games**：`templates/new-year/index.html`、`charades.html`、`whisper-game.html`（以及必要的页面内样式/脚本；不要修改其它文件）。
- **ui-homework**：`templates/homework.html`、`homework_publish.html`、`homework_edit.html`、`homework_delete.html`、`submissions.html`、`label_edit.html`、`subjects.html`、`static/js/homework.js`。

> 除 ui-core 外不要修改 `base.html`、`app.css`、`app.js`；需要额外样式请放在各自模板 `{% block head %}` 中。写作用域以外文件如需改动，先在任务中说明或交给 lead。模板中不要新增对受保护 static 资源的引用（公开页面特别注意）。

## 6. 测试约定

- 所有页面正常渲染，无 500；匿名访问 `/902504` 及其子页面/API 被重定向登录或返回 401 JSON。
- 匿名访问非白名单 `/static/...` 被拦截；登录后可访问；文件中心 `/file`、预览、下载均需登录。
- 登录 Cookie 中不再出现密码或明文姓名/学号；session Cookie 为 HttpOnly。
- 密码文件迁移为哈希；错误密码提示统一；连续失败触发限流。
- 所有 POST 带 CSRF token 才能成功。
- 作业板所有入口维护提示（503），数据文件未改动；关闭配置开关后旧页面可访问。
- 首页、公告、文件、AI 等页面无明显样式错乱；模板无未解析的 `url_for` endpoint。
