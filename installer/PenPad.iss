; PenPad 安装包（Inno Setup）
; ---------------------------------------------------------------------------
; 编译：powershell -NoProfile -ExecutionPolicy Bypass -File installer\build-installer.ps1
; 直接编译：ISCC.exe /DMyAppVersion=1.4.0 PenPad.iss
;
; 安装到谁：
;   用户级安装（{localappdata}\Programs\PenPad），不需要管理员。
;   为什么不是 Program Files：程序运行时要往自己目录写 penpad.log / token.txt /
;   penpad.ini，Program Files 下普通用户没写权限，装进去反而跑不起来。
;   代价是防火墙规则需要单独提权一次——由 penpad-firewall.ps1 自己弹 UAC 完成。
;
; 这一版**不**做代码签名（证书没买）。所以 Windows 第一次双击安装包会弹
; SmartScreen 的「已保护你的电脑」，点「更多信息 → 仍要运行」即可。
; ---------------------------------------------------------------------------

#define MyAppName "PenPad"
#define MyAppExeName "PenPad.exe"
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{7C3D0A4E-51B2-4A4C-9C1B-3E2F6A8D5B71}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=PenPad
AppPublisherURL=https://github.com/
DefaultDirName={localappdata}\Programs\PenPad
DefaultGroupName=PenPad
DisableProgramGroupPage=yes
OutputDir=..\dist-installer
OutputBaseFilename=PenPad-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=..\icon.ico
InfoAfterFile=安装后必读.txt
CloseApplications=yes
RestartApplications=no
AllowNoIcons=no

[Languages]
Name: "chs"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："
Name: "autostart";   Description: "开机自动启动（后台常驻，不弹窗口）"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
; 主程序目录（PyInstaller 产物，包含 _internal 里的 ffmpeg / wintab / 说明书）
Source: "..\dist\PenPad\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; 平板端 APK —— 用户要自己装到平板上
Source: "..\android\PenPad.apk"; DestDir: "{app}\android"; Flags: ignoreversion
; 安装后的脚本
Source: "first-run.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "penpad-firewall.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "penpad-autostart.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "平板安装说明.txt"; DestDir: "{app}"; Flags: ignoreversion
; 许可证与第三方声明（GPL 要求随分发附带）
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD-PARTY-NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\PenPad"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\首次设置引导"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\first-run.ps1"""; WorkingDir: "{app}"
Name: "{group}\卸载 PenPad"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PenPad"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PenPad"; ValueData: "wscript.exe ""{app}\penpad-autostart.vbs"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; 放行 8767/8768/8769。用户级安装没有管理员权限，脚本会自己弹一次 UAC；
; 用户点了取消也不影响安装，只是 Windows 首次连接时会自己弹防火墙询问。
; skipifsilent：静默安装（企业部署 / 自动化）不弹 UAC。交互安装照常弹一次。
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\penpad-firewall.ps1"" -Quiet"; StatusMsg: "正在配置 Windows 防火墙…"; Flags: runhidden skipifsilent
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\first-run.ps1"""; Description: "打开首次设置引导（推荐）"; Flags: postinstall nowait skipifsilent
Filename: "{app}\{#MyAppExeName}"; Description: "启动 PenPad"; Flags: nowait postinstall skipifsilent unchecked

[UninstallRun]
; 卸载时清掉防火墙规则。要提权，所以在脚本里自己处理。
; -Quiet：卸载时若拿不到管理员权限就安静跳过，绝不卡住卸载流程
Filename: "{sys}\taskkill.exe"; Parameters: "/IM PenPad.exe /F /T"; Flags: runhidden; RunOnceId: "PenPadKillBeforeUninstall"
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\penpad-firewall.ps1"" -Remove -Quiet"; Flags: runhidden; RunOnceId: "PenPadFirewallRemove"

[UninstallDelete]
; 运行时生成的文件（安装目录里原本没有）
Type: filesandordirs; Name: "{app}\penpad.log"
Type: filesandordirs; Name: "{app}\penpad-server.log"
Type: filesandordirs; Name: "{app}\pen_trace.log"
Type: filesandordirs; Name: "{app}\_ui_hang.log"
Type: filesandordirs; Name: "{app}\token.txt"
Type: filesandordirs; Name: "{app}\pair.png"

[Code]
// 装之前先把在跑的 PenPad 结束掉。
//
// 为什么不能只靠 CloseApplications=yes：PyInstaller 打出来的程序不响应
// Restart Manager 的关闭请求，实测升级时文件被占用、装完还是旧文件。
// 这里直接 taskkill /T，连带它拉起来的 ffmpeg 一起结束。
procedure KillPenPad();
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM PenPad.exe /F /T',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    KillPenPad();
end;
