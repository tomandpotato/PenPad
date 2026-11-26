' PenPad silent launcher - no console window.
'
' Resolves its own folder at runtime, so the install path may contain
' any characters (including Chinese) without an encoding problem.
'
' Auto-start is registered in HKCU\Software\Microsoft\Windows\CurrentVersion\Run
' as:  wscript.exe "<this file>"
' No administrator rights are required anywhere in this chain.
Dim fso, sh, here
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\run_penpad_hidden.ps1""", 0, False
