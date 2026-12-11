---
id: KB-005
title: VPN connection failure / timeout
category: network
tags: vpn, timeout, error 800, error 638, remote access, connection failed, IKEv2, SSTP, L2TP
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). Port requirements are protocol-standard; confirm our VPN gateway details (type, server name) from the network team's config sheet before publishing.

## Symptoms
- "The VPN connection failed to connect. The VPN server may not be available." or error 800 / 638 ("unable to establish the VPN connection" / "the request has timed out").
- Connect button spins, then times out; general internet works fine with the VPN off.
- VPN works from one network (office/home) but fails from another (hotel, public Wi-Fi, tethering).

## Likely causes
- Wrong connection settings: server name/ address, VPN type, or sign-in method mistyped (very common with manually added connections).
- Underlying internet connectivity problem — the VPN cannot work without it.
- System clock badly wrong: certificate validation fails and the server refuses the connection.
- Firewall/antivirus blocking the VPN client or its protocol ports.
- Network blocks the VPN protocol (public Wi-Fi often blocks UDP; IKEv2/L2TP need UDP 500/4500, L2TP also UDP 1701, SSTP needs TCP 443).
- VPN virtual adapter (TAP/Wintun/vendor) missing or corrupted after an update.
- VPN server-side outage or capacity problem.

## Resolution steps
1. Confirm general internet works with the VPN disconnected (load a few sites). If not, the problem is the local connection, not the VPN — fix that first (see KB-007 for Wi-Fi).
2. Check date & time are set automatically and correct (Settings > Time & language) — certificate validation fails silently when the clock is off.
3. Verify the connection profile against the IT-provided values: Settings > Network & internet > VPN > select connection > Advanced options — server name/address, VPN type, login method. Any mismatch: fix it, or delete the connection and re-add it from the IT instructions.
4. Test the protocol path: for SSTP, `Test-NetConnection <vpn-server> -Port 443`. For IKEv2/L2TP the traffic is UDP (500/4500, plus 1701 for L2TP) — a TCP port test cannot confirm UDP passage, so ask the network team to verify the UDP path and gateway logs if steps 1-3 pass.
5. Check Windows Security > Firewall & network protection > Allow an app through firewall — make sure the VPN client/app is allowed on the networks in use; conflicts often appear right after an antivirus update.
6. Device Manager > Network adapters: confirm the VPN's virtual adapter exists with no warning icon; missing/corrupted adapter → reinstall the VPN client.
7. Isolate the network: try the VPN from a phone hotspot or a different network. Works elsewhere → the original network is blocking the protocol; works nowhere → client or server side.
8. Collect evidence for escalation: exact error code, timestamp of the attempt, and the latest RasClient event (Microsoft-Windows-RasClient/Operational log, event 20227) — `Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-RasClient/Operational'; Id=20227} -MaxEvents 10`.
9. If client-side checks (1-8) pass and the error persists: escalate to the network team with the error code, timestamp, and protocol — they check gateway logs/capacity.

## Escalation
- Network team: multiple users on the same site/network failing; RasClient shows the gateway not responding; UDP path suspected blocked.
- Endpoint team: single user, adapter/driver corruption, or settings verified correct but client still fails after reinstall.

## References
- Troubleshoot L2TP/IPSec VPN client connection (silent IPSec failures, certificate/preshared-key causes): https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/l2tp-ipsec-vpn-client-connection-issue
- Error codes for dial-up or VPN connections (error 800/638 definitions): https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/error-codes-for-dial-up-vpn-connection
- Windows built-in VPN connection settings & troubleshooting overview: https://support.microsoft.com/en-us/windows/experience/connectivity-networking/fix-wi-fi-connection-issues-in-windows (network-reset step referenced there also applies to VPN client reinstalls)
