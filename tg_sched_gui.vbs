Option Explicit

Dim fso, shell, scriptDir, py, args, cmd, i, raw
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
py = shell.Environment("PROCESS").Item("TG_SCHED_PYTHON")
If py = "" Then
    py = "pythonw"
End If

args = ""
For i = 0 To WScript.Arguments.Count - 1
    raw = Replace(WScript.Arguments(i), """", """""")
    args = args & " """ & raw & """"
Next

shell.CurrentDirectory = scriptDir
cmd = """" & py & """ """ & scriptDir & "\tg_sched_gui_qt.pyw""" & args
shell.Run cmd, 1, False
