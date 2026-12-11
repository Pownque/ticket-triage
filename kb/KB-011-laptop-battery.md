---
id: KB-011
title: Laptop battery drains fast / won't charge
category: hardware
tags: battery, charging, powercfg, battery report, adapter, drains, power
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- Battery lasts far less than it used to; laptop dies mid-meeting.
- "Plugged in, not charging" — or charges only while the laptop is off.
- Battery icon shows a red X, or percentage jumps / sudden shutdown at 15-20%.
- Stops charging at 80% / 60% (often intentional — see step 4).

## Likely causes
- Two distinct fault classes — separate them first: **drains fast but charges normally** = power-consumption fault (fixable in Windows); **won't charge at all** = charger, port, driver, battery, or charge-limit fault (settings will NOT fix it).
- Worn battery: full-charge capacity far below design capacity — no setting restores it; replacement is the fix.
- Underpowered/wrong charger or cable (USB-C laptops negotiate wattage; a phone charger won't cut it).
- Battery driver glitch (Windows misreports charge state).
- Vendor charge-limit utility enabled by design (Dell Power Manager, Lenovo Vantage, HP firmware — cap at ~80%).
- Background apps / sleep blockers draining the battery.

## Resolution steps
1. Triage: unplug and watch the percentage drain during normal work; plug back in and watch for the charging icon. Classify: drains-fast vs. won't-charge (per Symptoms above).
2. Generate the battery report: admin Terminal/Command Prompt > `powercfg /batteryreport /output "$env:USERPROFILE\Desktop\battery-report.html"`. Open it; under **Installed batteries** compare **Design Capacity** vs **Full Charge Capacity**. A full-charge figure far below design (Dell's guidance: below ~40%) = worn battery → order a replacement (step 8), skip the rest.
3. Won't-charge path — physical first: inspect charger tip and port for damage/debris (no metal in ports); try a different wall outlet; use the manufacturer-supplied charger/cable of correct wattage; try the other USB-C port if the model has one. Check the taskbar battery flyout for "Slow charger" / "Discharging while plugged in" hints.
4. Check for an intentional charge limit: a heart icon / "Smart charging" notice, or the vendor power utility capping at 80%. If this is by design, explain to the user and close — do not "fix" it.
5. Reinstall the battery driver: Device Manager > Batteries > right-click **Microsoft ACPI-Compliant Control Method Battery** > Uninstall device > restart (Windows reinstalls it). Fixes misreported charge states.
6. Drains-fast path — find the consumer: Settings > System > Power & battery > Battery usage (per-app, last 24h). Kill the top unexpected app; disable unneeded startup apps (Task Manager > Startup apps). Apply energy recommendations; set Power mode to Best power efficiency. For deeper analysis run `powercfg /energy` (admin) and fix the errors it lists.
7. Update BIOS/firmware and run the vendor's boot-menu hardware diagnostics (test battery + adapter directly, report fault codes) — Dell/Lenovo/HP all ship these.
8. If the report shows severe wear, or the correct charger cannot raise the charge while the laptop is OFF, or the connector only works at certain angles, or the battery/casing is **swollen**: stop using and charging immediately (swollen = safety issue — do not press or puncture), arrange hardware service/replacement.
9. Record the outcome on the asset record (serial, battery health, replacement ordered) per our asset procedure.

## Escalation
- Hardware/vendor support: confirmed battery wear (replacement), failed vendor diagnostics, swollen battery (safety — follow our hazardous-battery handling procedure), or charger that fails with a known-compatible replacement.

## References
- powercfg command-line options (batteryreport, energy — Microsoft): https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/powercfg-command-line-options
- Battery loses charge quickly — battery-report workflow, charging-equipment checks, when to arrange service (Microsoft Q&A): https://learn.microsoft.com/en-us/questions/6070992/battery-loses-charge-quickly
- How to Generate a Battery Report Using the POWERCFG Command (Dell KB — 40% design-capacity replacement guidance): https://dell.com/support/kbdoc/en-us/000130117/how-to-generate-battery-report-using-the-powercfg-command
- Caring for your battery in Windows (swollen-battery safety): https://support.microsoft.com/windows/experience/power-battery/caring-for-your-battery-in-windows
