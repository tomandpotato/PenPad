' PenPad 开机自启（后台服务，无窗口）
'
' 注册位置：HKCU\Software\Microsoft\Windows\CurrentVersion\Run
'           wscript.exe "<安装目录>\penpad-autostart.vbs"
'
' 为什么用 vbs 中转：Run 键里塞带引号的长路径很容易错，而且 --server
' 模式不带参数时行为会变。vbs 只干一件事：按自己所在目录启动 PenPad.exe。
Dim fso, sh, here, exe
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
exe = here & "\PenPad.exe"
If Not fso.FileExists(exe) Then WScript.Quit 1
sh.CurrentDirectory = here
' 第二个参数 0 = 窗口隐藏；-display auto 让它自己挑主屏
sh.Run """" & exe & """ --server", 0, False
