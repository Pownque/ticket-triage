---
id: KB-014
title: Printer offline / not printing / jam & quality
category: hardware
tags: printer, offline, spooler, print queue, jam, shared printer, drivers
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- Printer shows "Offline" in Windows though it is powered on.
- Jobs sit in the queue ("Error - Printing" / "Spooling" forever) and never print.
- Prints garbled pages, blank pages, or streaks (quality issues).
- Paper jam or "cover open" errors.

## Likely causes
- Stuck print jobs blocking the queue / Print Spooler service stopped or hung.
- Printer truly offline: power, cable, or (for network printers) Wi-Fi/Ethernet link or IP change.
- Outdated or corrupted printer driver (especially after OS updates).
- "Use Printer Offline" toggled in the queue, or printer set as default incorrectly.
- Physical: jam, empty tray, wrong paper type for the job.

## Resolution steps
1. Physical check first: printer powered on, no error light, no jam, paper loaded, correct tray. Print a test page from the printer's own menu — if the printer's self-test fails, it's a device problem (step 8), not a Windows problem.
2. Scope it: can OTHERS print to the same printer? Others can → the problem is this user's PC/queue (continue). Nobody can → the problem is the device/network/print server (steps 6-7).
3. Clear the queue: Settings > Bluetooth & devices > Printers & scanners > printer > Open print queue > select all documents > Cancel. If jobs are stuck, reset the spooler: Services > **Print Spooler** > Restart; if that fails, stop the service, delete all files in `C:\Windows\System32\spool\PRINTERS`, start the service (admin: `net stop spooler` / delete / `net start spooler`).
4. Offline status: in the print queue, Printer menu — make sure **"Use Printer Offline" is unchecked** and "Use Printer Paused" is off. Then set the printer as default (turn OFF "Let Windows manage my default printer" first if the Set-as-default option is missing).
5. Re-add/reinstall the printer if it still misbehaves: Settings > Printers & scanners > Remove device, then re-add (or install the latest OEM driver — Microsoft's printer-fix flow treats an outdated driver as a primary cause). For shared/network printers, verify the share path and ping the printer's IP if it's TCP/IP-connected.
6. Network printers: confirm the printer holds its expected IP (print a network config page from the printer menu). IP changed → update the printer port/queue on clients or set a static IP/DHCP reservation. Check the printer's link light / Wi-Fi status.
7. Quality issues: run the printer's head-clean/calibration from its menu; check toner/ink level and paper type settings in the driver matching the loaded paper; garbled output on one app only → that app's driver rendering (try printing a different document/PDF).
8. Device faults (self-test fails, persistent error codes): follow the vendor's error-code support page for the model; hardware service/replacement per asset procedure.

## Escalation
- Facilities/print-vendor support: multi-user outage on a shared/MFD printer, consumables (toner/drum) replacement, hardware fault codes.
- Endpoint team: driver conflicts after OS updates across multiple PCs (check for a vendor driver update before reimaging).

## References
- Fix printer connection and printing problems in Windows (driver install, spooler clear/reset, offline status): https://support.microsoft.com/en-us/windows/hardware/printer/fix-printer-connection-and-printing-problems-in-windows
- Troubleshooting offline printer problems in Windows (troubleshooter, power-cycle, queue, spooler, remove/reinstall): https://support.microsoft.com/en-us/windows/hardware/printer/troubleshooting-offline-printer-problems-in-windows
- Printer Not Responding (verification order: connection, state, driver, spooler): https://learn.microsoft.com/en-us/troubleshoot/windows-server/printing/printer-not-responding
- Printing issues caused by Print Spooler service not running (service restart, GPO/AV conflicts): https://learn.microsoft.com/en-us/troubleshoot/windows-server/printing/print-spooler-service-not-running
