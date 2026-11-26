# 平板 APK 签名（release）

> 这页是给以后发版的人（包括未来的我）看的。**密钥和口令都不进 git。**

## 现在用的是什么

| 项 | 值 |
|---|---|
| keystore | `android/release.keystore`（RSA 4096，有效期 10000 天） |
| alias | `penpad` |
| 证书 | `CN=PenPad, OU=Release, O=PenPad, L=NA, ST=NA, C=CN` |
| SHA-256 | `6209b6a515f4bf02b2fc46680d89a511506c1794ca3afca0737ef8e4de6be520` |
| 口令 | `android/keystore.properties`（本机文件，已被 .gitignore 忽略） |

生成于 2026-11-19。之前所有 APK 用的都是 `debug.keystore`（口令公开，
任何人都能签一个「PenPad 更新」装到用户机器上），从这一版起不再使用。

## 备份（最重要的一条）

**把这两样一起离线备份：**

- `android/release.keystore`
- `android/keystore.properties`

丢了会怎样：以后所有新版都不能覆盖升级，用户必须卸载旧版重装，
应用数据全没。这不是「重新生成一个」能解决的——签名不同就是不同的 App。

建议：拷到 U 盘 + 密码管理器里各存一份。

## 构建

有 `keystore.properties` 时自动走 release 签名：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File android/build.ps1
```

自用想用 debug 签名（比如临时装机测试）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File android/build.ps1 -Debug
```

构建结束会打印证书 DN 和 SHA-256，确认是 `OU=Release` 那一份就对了。
versionCode 每次自动 +1，跟 `AndroidManifest.xml` 一起提交。

> 注意：`build.ps1` 开头带 UTF-8 BOM。用编辑器另存时别把 BOM 去掉，
> 否则 Windows PowerShell 5.1 会按 ANSI 读中文注释，报出莫名其妙的
> 括号错误。在 WSL/MSYS 里改完可以用 `file` 检查，或直接用 Python
> 补回 `\xef\xbb\xbf`。

## 换签名之后平板上要做的事

debug 签名的包 **不能** 覆盖升级到 release 签名。平板上如果装过旧版：

1. 卸载旧 PenPad（系统设置里卸载，或者 `adb uninstall com.penpad.app`）
2. 装新 APK

`first-run.ps1` 里调 `adb install -r` 时如果报 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`，
就是这一条。

## 以后要换 keystore 吗

不要。1.0 发布之后换密钥 = 所有用户重装。除非密钥泄露，否则不换。

PC 端的代码签名是另一件事：那是「安装包/EXE 的 Authenticode 签名」，
需要买公共 CA 的证书（约 ¥3000~5000/年），和这里的 APK 签名没有关系。
