# legacy/ —— 已归档、不再由应用提供的文件

这里的文件**不会被 Flask 路由、模板或文件中心使用**，仅作为历史资料保留，便于将来需要时取回。
当前主程序（`homeworkboard/` + `templates/` + `static/`）不依赖本目录。确认不再需要后，可整体删除本目录。

## 归档内容

| 原路径 | 归档原因 |
|---|---|
| `templates/classroom_game.html`、`static/css/classroom_game.css`、`static/js/classroom_game.js` | “上课小动作”小游戏没有后端路由/多人同步实现，原 `app.py` 中也没有对应路由，页面不可达且依赖旧 `fun_name` Cookie。 |
| `templates/campus_legend/`、`static/campus_legend/` | “校园传说”游戏同样没有后端路由与 Socket.IO 服务端，属于未完成功能。 |
| `static/fontawesome-free-6.4.0-web/` | 重构后所有页面不再引用本地 Font Awesome；公共页使用内联符号/文字，登录页与元旦页使用外链或内联样式。 |
| `static/css/bootstrap.min.css`、`static/js/bootstrap.bundle.min.js`、`static/js/jquery-3.7.1.min.js`、`static/js/jquery-ui.min.js` | 重构后模板（含作业板恢复后的页面）均为原生 HTML/CSS/JS，不再依赖 Bootstrap / jQuery。 |
| `static/css/homework.css`、`static/css/homework_publish.css` | 旧作业板样式，已被各模板 `{% block head %}` 内联样式 + `static/css/app.css` 取代。 |
| `package.json`、`package-lock.json` | 原项目用 npm 安装 bootstrap/bootstrap-icons 后复制到 `static/`；重构后无 Node 构建步骤，Flask 直接提供静态资源。 |

## 说明

- 这些文件仍保留原始内容，未做安全修复；**不要**把它们放回 `templates/` 或 `static/` 后直接对外提供服务。
- 归档不会改变 Git 历史中的原始版本；如需恢复某个功能，请先补齐后端路由、登录保护与安全审查后再放回。
