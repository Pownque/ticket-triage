' StartUp-TriageUI.vbs - open the ticket-triage dashboard on demand (double-click me).
' Verified shape (local-tool-builder / windows-hidden-launchers): hidden pythonw
' (window style 0) + --open, launched with False (do NOT wait - the server runs
' independently; True would block cscript forever).
' The server probes its own port before bind, so a second click just re-opens
' the browser tab instead of spawning a duplicate server. No background server:
' the page heartbeats while a tab is open, and closing the last tab stops the
' server ~7 s later (goodbye beacon). --tab-timeout 90 is the crash backstop.
' Interpreter is an ABSOLUTE path (built from %LOCALAPPDATA%, no hardcoded
' username) to the stable user-installed pythonw - never bare `python`
' (the first PATH hit here is a Hermes venv that drifts).
Set sh = CreateObject("WScript.Shell")
q = Chr(34)
pyw = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python313\pythonw.exe"
sh.Run q & pyw & q & " " & q & "D:\AI\ticket-triage\triage.py" & q & " serve --open", 0, False