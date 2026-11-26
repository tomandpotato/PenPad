# 安装包（Inno Setup）

> 产物：`dist-installer/PenPad-Setup-<版本>.exe`（约 11~12 MB）
> 安装位置：`%LOCALAPPDATA%\Programs\PenPad`（用户级，不需要管理员）

## 一次完整发版

```powershell
# 1. 改版本号（唯一来源）
notepad version.py            # VERSION = "1.5.0"

# 2. 平板 APK（会自动 +1 versionCode 并同步 version.py）
powershell -NoProfile -ExecutionPolicy Bypass -File android/build.ps1

# 3. 主程序 + 安装包
powershell -NoProfile -ExecutionPolicy Bypass -File installer/build-installer.ps1
```

第 3 步会自动跑 `pack.ps1`（PyInstaller）。已有 `dist/PenPad` 想跳过：

```powershell
powershell -File installer/build-installer.ps1 -SkipExe
```

## ISCC 在哪

构建脚本按顺序找：

1. `tools/InnoSetup7/ISCC.exe`（项目自带，`tools/` 不进 git）
2. PATH 里的 `ISCC.exe`
3. `-Iscc <路径>` 手动指定

第一次用：从 <https://jrsoftware.org/isdl.php> 下 Inno Setup，静默解到 `tools/InnoSetup7`：

```powershell
# 下的是安装器，装到项目目录里就是绿色的（不需要管理员）
.\innosetup-7.1.1-x64.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART ^
  /DIR="%CD%\tools\InnoSetup7"
```

## 安装器做什么

| 动作 | 说明 |
|---|---|
| 装程序 | `dist/PenPad` 整个目录 → `%LOCALAPPDATA%\Programs\PenPad` |
| 带 APK | `android/PenPad.apk` → `{app}\android\PenPad.apk`，平板装这个 |
| 防火墙 | 放行 TCP 8767 / UDP 8768 / TCP 8769（`penpad-firewall.ps1` 自己提权，弹一次 UAC） |
| 首次引导 | 勾选后打开 `first-run.ps1`：检查 APK / 虚拟屏 / 防火墙 / adb / 显卡 |
| 开机自启 | 可选，写 `HKCU\...\Run`，指向 `penpad-autostart.vbs` |
| 安装/升级前 | `taskkill /IM PenPad.exe /F /T`——PyInstaller 的程序不响应 Restart Manager，不先结束它，升级时文件被占、装完还是旧文件（实测踩过） |
| 卸载 | 先结束 PenPad，再删程序目录、快捷键、防火墙规则 |

**为什么装用户目录而不是 Program Files**：程序运行时往自己目录写
`penpad.log` / `token.txt` / `penpad.ini`，Program Files 下普通用户没写权限。

## 现在还没做的

- **PC 代码签名**：没买证书（约 ¥3000~5000/年）。所以：
  - 用户第一次双击安装包会看到 SmartScreen「未知发布者」→ 更多信息 → 仍要运行
  - 国内杀软可能误报 PyInstaller 产物
  - 这一步没有代码能绕过，只能买证书
- 自动下载并自我替换：只做「提示有新版本 + 打开下载页」，不做静默自更新
  （PyInstaller 目录替换到一半会留下半个程序）
- 驱动自动安装：VDD 只检测并提示，不代装（驱动签名/提权另说）

## 本地验证（2026-11-19 实测过）

编译成功不等于装得上。最小自测：

1. 双击安装包走完向导 → 桌面/开始菜单快捷方式、卸载注册表键都在
2. 打开 PenPad，底部显示 `v1.5.0`
3. 开始菜单 →「首次设置引导」→ 五项检查：APK / 虚拟屏 / 防火墙 / adb / 显卡
4. **不关程序直接卸载** → 程序被结束、目录和快捷方式全清（验证 taskkill 生效）
5. 卸载后再装一次，确认没有残留挡路

### 自动化/命令行测试的两个坑

- **Inno 安装器从本工作区路径直接运行会 `exit=1` 且不写日志**，连
  Inno Setup 自己的安装器也一样；**复制到 `%TEMP%` 再跑就正常**。
  这是测试环境的怪癖，不是产物坏了——别急着重新编译。
- `/DIR=` 参数里的路径含空格（用户名带空格很常见）时**必须加引号**，
  否则安装器会把路径截断成 `C:\Users\wo`，报「无法创建目录，错误 5」。

静默安装（自己用，注意会跳过防火墙和首次引导）：

```powershell
$temp = Join-Path $env:TEMP 'PenPad-Setup.exe'
Copy-Item dist-installer\PenPad-Setup-1.5.0.exe $temp -Force
$a = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/SP-',
       '/DIR="' + (Join-Path $env:LOCALAPPDATA 'Programs\PenPad') + '"')
(Start-Process $temp -ArgumentList $a -Wait -PassThru).ExitCode   # 0 = 成功
```
