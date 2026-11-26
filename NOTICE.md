# NOTICE

## 版权

Copyright (C) 2026 tomandpotato

本项目以 [GPL-3.0](LICENSE) 发布。下面两条是 GPL 之外单独写的边界：商标不在授权范围内，第三方组件的许可证各自归各家。

## 商标

PenPad 的名称与图标**不属于** GPL-3.0 授权范围。

- 你可以自由修改、编译、分发本项目的代码；
- 但基于本项目的修改版**必须改名、更换图标**，不得让用户误以为是官方版本；
- 官方版本指本仓库发布的构建，以及维护者本人发布的构建。

## 第三方组件

| 组件 | 许可证 | 说明 |
|---|---|---|
| FFmpeg（自编 slim 版，独立进程调用） | LGPL-2.1-or-later | 许可证全文与构建参数见 `vendor/ffmpeg-slim/` |
| wintab32.dll（pain-studio-mask） | MIT | `wintab/LICENSE-pain-studio-mask.txt` |
| Virtual Display Driver | MIT | `vdd-setup/LICENSE-Virtual-Display-Driver.txt` |

## 安全边界

PenPad 会向本机注入合成的笔/指针事件，用于把平板上的笔迹还原到 PC。
它**只有**这一种用途：不记录键盘、不联网上传、不隐藏进程。
只应连接到你自己的设备。
