"""示例本地配置：复制为 config.py 后按需修改（config.py 已被 .gitignore 忽略）。

推荐优先使用环境变量配置机密项；环境变量会覆盖本文件里的同名配置。
生成密码哈希：``python manage.py hash-password``

本文件不随仓库提交密钥；``config.py`` 也不会被提交。
"""
from homeworkboard.config import Config as BaseConfig


class Config(BaseConfig):
    # 公共 AI 提示词 / 预设问答的“查看密码”与“编辑密码”哈希。
    # 留空则无法通过验证（功能默认关闭，安全优先）。
    AI_SYSTEM_SEE_PASSWORD_HASH = ""
    AI_SYSTEM_EDIT_PASSWORD_HASH = ""
    # 恢复作业板后“清空全部作业”的密码哈希（作业板维护期间不会用到）。
    HOMEWORK_CLEAR_PASSWORD_HASH = ""

    # 一般无需在文件中写 SECRET_KEY：未配置时会在 DATA_DIR/.secret_key 自动生成并持久化。
    # 也可以使用环境变量 SECRET_KEY。

    # 可选：作业板恢复为公开访问（默认维护中）。
    # HOMEWORK_MAINTENANCE = False
    # HOMEWORK_REQUIRE_LOGIN = False   # True 时恢复后仍需登录
    # HOMEWORK_MAINTENANCE_UNTIL = "2027-01-01 08:00"

    # 可选：信任的反向代理（逗号分隔 CIDR）；为空则忽略所有 X-Forwarded-For。
    # TRUSTED_PROXIES = "127.0.0.1"
    # 可选：额外管理员 IP/CIDR（与 data/ips.json 的 admin_ips 合并）。
    # ADMIN_IPS = ""
    # 本地配置的管理员账号（学号列表或逗号分隔字符串）；默认 90250404、90250400。
    # 管理员账号可访问 /902504/admin 管理后台，并拥有删除内容、清空公共聊天、
    # 免密查看/编辑公共提示词与预设问答等权限；页面中添加的管理员保存在 data/admins.json。
    # ADMIN_ACCOUNTS = ("90250404", "90250400")

    # 可选：开发服务器监听端口（逗号分隔，默认同时监听 2026 与 2027）。
    # PORTS = "2026,2027"


config = {
    "default": Config,
    "development": Config,
    "production": Config,
    "testing": Config,
}
