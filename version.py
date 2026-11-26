# -*- coding: utf-8 -*-
"""PenPad 版本号 —— 全项目唯一来源。

为什么要单独一个文件：
    · 界面底部要显示版本
    · 更新检查要拿它跟线上比
    · 安装包/文档要写同一串数字
    以前版本号散落在 manifest、bat、README 里，一改就漏一个。

发布时改这里，然后同步 android/AndroidManifest.xml 的 versionName
（versionCode 由 android/build.ps1 自动 +1，不用手改）。

更新源（UPDATE_FEED_URL）留空 = 完全不联网。
    PenPad 的默认策略是「离线优先」：不发任何请求，用户也不会被
    莫名其妙的网络等待卡住。要开启检查，配一个静态 JSON 的地址：

        https://example.com/penpad/update-feed.json

    JSON 格式（见 docs/update-feed.example.json）：

        {
          "version": "1.4.0",
          "url": "https://.../PenPad-Setup-1.4.0.exe",
          "notes": "修了 xx，加了 yy",
          "android": {"versionCode": 3, "versionName": "1.0.1"}
        }

    也可以用环境变量 PENPAD_UPDATE_FEED 覆盖，方便测试。
"""

APP_NAME = "PenPad"
VERSION = "1.5.0"

# 配套的平板 APK。versionCode 由 android/build.ps1 每次构建自动 +1，
# 构建脚本会顺手把这里也改掉，正常不用手填。
ANDROID_VERSION_CODE = 6
ANDROID_VERSION_NAME = "1.0.1"

# 留空 = 不检查更新
UPDATE_FEED_URL = ""

# 更新检查的超时（秒）。不配置时根本不发请求，这个值也就用不上。
UPDATE_TIMEOUT = 5.0
