---
id: KB-013
title: External monitor / docking station not detected
category: hardware
tags: monitor, dock, usb-c, display, external screen, no signal, drivers, win+ctrl+shift+b
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- External monitor shows "No signal" / does not appear in Settings > System > Display.
- Docking station stopped working (monitors, USB ports, or network through the dock) — often after a dock firmware update or Windows update.
- "We didn't find another display" when using Detect.
- One monitor works but a second one never does.

## Likely causes
- Wrong projection mode (project mode not set / stuck on PC-screen-only) — press Win+P first, always.
- Cable/adapter fault or wrong port: not all USB-C ports carry video (need DisplayPort Alt Mode); not all USB-C cables support video; display splitters duplicate, never extend.
- Graphics driver broken or changed by an update (roll back / reinstall).
- Dock firmware/state issue — USB-C/Thunderbolt Alt-Mode handshake stuck after an update or power event.
- Monitor input source set to the wrong port.
- Laptop/dock simply cannot drive the number of displays requested (check adapter capability).
- OS update regression (documented cases, e.g., 25H2 + USB-C docks; residual power drain resolved some).

## Resolution steps
1. Press **Windows logo key + P** and select **Extend** (or Duplicate). This alone fixes a large share of "no second display" tickets.
2. Physical layer: reseat every cable firmly (PC↔dock, dock↔monitor, dock power). Try a different video cable — if the new one works, the old was faulty. Check the monitor's input/source setting matches the actual port (HDMI 1 vs 2, DP, USB-C).
3. Reset the graphics driver without rebooting: **Win + Ctrl + Shift + B** (screen blinks). Then restart the PC if that alone doesn't restore the display.
4. Isolate the path — reduce to the minimum chain **PC → dock → monitor** (unplug other dock peripherals):
   a. Monitor directly to the PC (if the PC has a video port): works direct but not through the dock → the dock/USB-C path is the problem, not the monitor.
   b. Monitor through the dock on another PC (if available): fails everywhere → dock is faulty; works → laptop/driver side.
5. Dock power reset (clears stuck PD/Alt-Mode handshake — documented fix after firmware updates): shut down the PC; disconnect the dock from the PC; unplug the dock's power adapter; disconnect monitor/peripherals; leave the dock unpowered ~60 seconds (or hold its power button 30s); reconnect dock power first and wait for its init LED sequence; then reconnect the USB-C cable to the PC (directly, no hub/adapter); start the PC.
6. Driver layer: Device Manager > Display adapters — if a warning icon or a recent update precedes the failure: **Roll Back Driver** (Properties > Driver), or uninstall the device (check "Attempt to remove the driver") and reboot / reinstall from the OEM. Also update dock firmware and laptop BIOS/Thunderbolt firmware from the vendor — dock vendors ship fixes for detection regressions.
7. USB-C capability check (laptops with mixed ports): not every USB-C port supports video — confirm the port used supports DisplayPort Alt Mode / Thunderbolt (check the laptop spec or the port symbol; System Information shows port capabilities). Use the port marked for display/dock, and the cable that came with the device.
8. Multiple monitors: verify the adapter/dock actually supports the display count requested (one video output = one external monitor by default; a splitter will NOT extend). For 2+ external displays you need a dock/adapter that the PC supports.
9. If detection broke immediately after a Windows update across a model fleet: check for a documented OS regression and a vendor fix; residual power drain (hold power button 30s, extended reboot) has resolved some cases.

## Escalation
- Hardware/asset team: dock or monitor confirmed faulty by isolation (steps 4a/4b) — swap per asset procedure.
- Endpoint team: fleet-wide detection failure after an OS update (driver/firmware regression — open a vendor case with the isolation results).

## References
- Troubleshoot external monitor connections in Windows (Win+P, cables, driver reset Win+Ctrl+Shift+B, roll back/reinstall driver, multi-monitor limits): https://support.microsoft.com/en-us/windows/hardware/display-graphics/troubleshoot-external-monitor-connections-in-windows
- Display not detected through USB-C dock (dock power reset + handshake re-init, direct-vs-dock isolation): https://learn.microsoft.com/en-us/answers/questions/6052864/display-not-detected-through-usb-c-dock
- USB-C port not recognizing external monitors (Alt Mode / port capability checks): https://learn.microsoft.com/en-gb/answers/questions/6036657/usb-c-port-is-not-recognizing-my-external-monitors
