Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoRoot = fso.GetParentFolderName(scriptDir)
appScript = repoRoot & "\src\agy_voice_input.pyw"
cfgPath = repoRoot & "\config.json"

pythonw = "pythonw.exe"
If fso.FileExists(cfgPath) Then
    Set ts = fso.OpenTextFile(cfgPath, 1, False)
    raw = ts.ReadAll
    ts.Close
    Set re = New RegExp
    re.Pattern = """pythonw_path""\s*:\s*""([^""]+)"""
    re.IgnoreCase = True
    Set matches = re.Execute(raw)
    If matches.Count > 0 Then
        cand = Replace(matches(0).SubMatches(0), "\\", "\")
        If fso.FileExists(cand) Then
            pythonw = cand
        End If
    End If
End If

sh.CurrentDirectory = repoRoot
sh.Run """" & pythonw & """ """ & appScript & """", 0, False
