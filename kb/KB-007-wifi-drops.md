---
id: KB-007
title: Wi-Fi disconnects, slow, or won't connect
category: network
tags: wifi, wireless, disconnects, drops, slow, wlan, adapter, signal
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- Wi-Fi connects but drops repeatedly / "Connecting..." loops.
- Wi-Fi is slow or unusable in part of the building.
- Wi-Fi adapter missing, disabled, or no networks visible.
- Connected to Wi-Fi but "No internet" (secured, limited).

## Likely causes
- Outdated or bad wireless driver/firmware — especially when problems started after a Windows update.
- Adapter power-saving turning the radio off ("Allow the computer to turn off this device to save power").
- Interference / channel congestion / coverage gaps (2.4 GHz vs 5 GHz, distance from AP).
- Corrupted wireless profile or TCP/IP stack state.
- Access point / controller problems (affects multiple devices in one area).
- VPN or proxy software interfering with the connection.

## Resolution steps
1. Run the Windows Network troubleshooter (Settings > Network & internet > Advanced network settings, or the Get Help app on Windows 11) and apply what it finds.
2. Quick state resets: toggle Airplane mode on/off; forget the network (Settings > Network & internet > Wi-Fi > Manage known networks) and reconnect with the password; reboot the laptop.
3. Isolate device vs. network: connect a phone or another laptop to the same SSID. If others also drop → go to step 9 (infrastructure). If only this device → continue.
4. Adapter health: Device Manager > Network adapters > the Wi-Fi adapter — confirm it is enabled, note driver version/date, and compare with the laptop manufacturer's latest driver (install it if older, especially if symptoms started after an update).
5. Power management: adapter Properties > Power Management tab > uncheck "Allow the computer to turn off this device to save power". Also set Control Panel > Power Options > Wireless Adapter Settings > Power Saving Mode to Maximum Performance.
6. Collect evidence before deeper changes: from an admin command prompt run `netsh wlan show interfaces`, `netsh wlan show networks mode=bssid`, and `netsh wlan show wlanreport` (writes an HTML report with recent sessions, disconnect reasons, adapter info). Check Event Viewer > Applications and Services Logs > Microsoft > Windows > WLAN-AutoConfig > Operational for disconnect reason codes.
7. If the profile/stack looks corrupt: reset TCP/IP state (admin): `netsh winsock reset`, `netsh int ip reset`, then `ipconfig /release`, `ipconfig /renew`, `ipconfig /flushdns`; reboot.
8. Separate LAN vs. ISP/internet: `ping <default-gateway-ip>` (from `ipconfig`). Gateway replies but internet doesn't → router/ISP side; gateway doesn't reply → local Wi-Fi/link problem.
9. If multiple devices in one area drop or roam badly: escalate to the network/facilities team — they review AP channel, power, and controller logs (the wlan report + reason codes from step 6 are exactly what they need).
10. Last resort for a single stubborn device: Settings > Network & internet > Advanced network settings > **Network reset** (removes and reinstalls all adapters, resets settings — note VPN clients/virtual switches may need reinstalling afterward).

## Escalation
- Network/facilities team: multi-device drops in one area, roaming failures, AP/controller suspicion (bring wlanreport + timestamps).
- Endpoint team: single device persisting after driver update + steps 4-8 (possible hardware — check whether the adapter disappears from Device Manager, which indicates a failing/disconnected card).

## References
- Wireless network connectivity issues troubleshooting (symptom-first guide, netsh diagnostics, WLAN-AutoConfig/ETW analysis, disconnect reason codes): https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/wireless-network-connectivity-issues-troubleshooting
- Fix Wi-Fi connection issues in Windows (troubleshooter, forget/reconnect, power settings, network commands, network reset): https://support.microsoft.com/en-us/windows/experience/connectivity-networking/fix-wi-fi-connection-issues-in-windows
