---
id: KB-012
title: Blue screen (BSOD) / unexpected restarts — triage & minidump analysis
category: software
tags: bsod, blue screen, stop code, crash, minidump, windbg, bug check, restart
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- "Your PC ran into a problem and needs to restart" with a stop code (blue screen), possibly followed by an automatic restart loop.
- Spontaneous reboots with no visible stop code (kernel error / black screen).
- Crashes cluster after a driver update, new hardware, or a specific application.

## Likely causes
- Faulty or outdated driver (most common — GPU, storage, network drivers top the list).
- Bad recent update (Windows or vendor firmware).
- Failing hardware: RAM, storage, overheating.
- Newly installed software/hardware conflicting at kernel level.

## Resolution steps
1. Capture the stop code: photograph or write down the stop code string shown on the screen (e.g., "IRQL_NOT_LESS_OR_EQUAL", "PAGE_FAULT_IN_NONPAGED_AREA", "CRITICAL_PROCESS_DIED") and note when it happened and what the user was doing. The code is the single most valuable data point.
2. Check for dump files: `C:\Windows\Minidump` (small dumps) and `C:\Windows\MEMORY.DMP` (full). If minidumps exist, copy + zip them for analysis (they may contain sensitive memory contents — handle per data-handling policy).
3. Identify the triggering driver/module: analyze the minidump with WinDbg (`!analyze -v`) — Dell's KB walks through this; the key output is the MODULE_NAME / probably-caused-by module. Look the stop code up in Microsoft's Bug Check Code Reference to narrow the subsystem.
4. Recent-change review (the fastest fix path in practice): what changed right before the first crash — Windows Update (Settings > Windows Update > Update history), driver updates, new hardware, new software? Undo the change: uninstall the update (`wusa /uninstall` or Settings > Update history > Uninstall updates), roll back the driver (Device Manager > Properties > Driver > Roll Back Driver), or remove the new hardware.
5. If no recent change: run hardware diagnostics — Windows Memory Diagnostic (`mdsched.exe`) for RAM, vendor boot-menu diagnostics (Dell ePSA / HP PC Hardware Diagnostics / Lenovo diagnostics) for storage and general health, and check temperatures/fan (dust, thermal throttling).
6. System file integrity: admin Terminal > `sfc /scannow`, then `DISM /Online /Cleanup-Image /RestoreHealth` if SFC reports unrepaired corruption.
7. If crashes started after a major Windows feature update and diagnostics are clean: consider "Reset this PC > Keep my files" as the supported repair path (back up first; re-enrollment/reimaging per our device policy).
8. Loop protection: if the machine boot-loops, boot into Safe Mode (interrupt boot 3x into WinRE > Troubleshoot > Advanced > Startup Settings) and undo the recent change from there.

## Escalation
- Endpoint/imaging team: repeat BSODs with the same stop code after steps 4-6 (hardware replacement candidate — attach minidump analysis), BSODs across a model fleet (possible bad driver batch — vendor support case), or BitLocker recovery prompts appearing alongside crashes.

## References
- How to Analyze Blue Screen Dump Files Using WinDbg (Dell KB — minidump workflow): https://www.dell.com/support/kbdoc/en-us/000149411/how-to-read-mini-dump-files
- Bug Check Code Reference (stop code definitions — Microsoft): https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/bug-check-code-reference2
- Troubleshooting Windows unexpected restarts and stop code errors (Microsoft support): https://support.microsoft.com/en-us/windows/experience/performance-optimization/troubleshooting-windows-unexpected-restarts-and-stop-code-errors
