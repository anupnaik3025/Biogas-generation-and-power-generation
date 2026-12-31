Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pyExe = baseDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyExe) Then
  pyExe = "pythonw.exe"
End If
shell.CurrentDirectory = baseDir
shell.Run """" & pyExe & """ """ & baseDir & "\run.py""", 0, False
