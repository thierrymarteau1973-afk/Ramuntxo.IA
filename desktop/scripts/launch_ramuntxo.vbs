Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
rootDir = fso.GetParentFolderName(fso.GetParentFolderName(scriptDir))
pythonw = rootDir & "\.venv\Scripts\pythonw.exe"
mainPy = rootDir & "\desktop\main.py"
shell.CurrentDirectory = rootDir
shell.Run """" & pythonw & """ """ & mainPy & """", 0, False
