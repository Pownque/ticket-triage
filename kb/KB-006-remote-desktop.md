---
id: KB-006
title: Remote Desktop (RDP) connection & credential failures
category: network
tags: rdp, remote desktop, credentials did not work, 3389, nla, terminal services
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). The Windows Hello/PIN interaction notes come from community-confirmed reports (Microsoft Q&A) — flagged inline.

## Symptoms
- "Your credentials did not work" even though the password is correct.
- Remote Desktop connects to nothing / "can't connect to the remote computer".
- RDP worked before a password change, now fails with saved credentials.

## Likely causes
- Stale cached credentials: Windows Credential Manager on the *connecting* machine still holds the old password and sends it automatically after a change.
- On the *target* machine: last local sign-in was with a Windows Hello PIN — on some setups (especially Microsoft-account sign-in) that state blocks RDP password authentication until the account has signed in with its password once.
- Wrong credential format (needs `DOMAIN\user`, `MicrosoftAccount\email`, or `.\localuser` as appropriate).
- "Only allow Windows Hello sign-in for Microsoft accounts on this device" enabled on the target — blocks password-based RDP for MSA.
- Remote Desktop not enabled on the target, or port 3389 blocked by firewall/network.
- NLA / CredSSP or domain trust issues on domain-joined machines.

## Resolution steps
1. Confirm the target allows RDP at all: Settings > System > Remote Desktop = On, and the target SKU supports hosting (Pro/Enterprise for Windows client). Check the machine is reachable: `Test-NetConnection <target> -Port 3389` from the connecting machine.
2. On the connecting machine, clear stale credentials: Control Panel > Credential Manager > Windows Credentials — remove any saved entry for the target host, then retry and type credentials manually.
3. Use the right username format for the account type: `DOMAIN\username` (domain account), `MicrosoftAccount\email@example.com` (Microsoft account), or `.\username` (local account on the target).
4. On the target machine: sign out and sign in **once with the password** (not the PIN). Community-confirmed behavior: after a password sign-in, RDP with the same identity starts working; if the target only offers PIN login, use the "I forgot my PIN" flow to force one password sign-in.
5. On the target, check Control Panel > Accounts > Sign-in options > additional settings: if "For improved security, only allow Windows Hello sign-in for Microsoft accounts on this device" is ON, RDP with a Microsoft account will fail — turn it OFF when password-based RDP is required.
6. After any password change, re-enter credentials manually in the RDP prompt instead of reusing saved ones; re-save only after a successful login.
7. If authentication still fails on a domain-joined target: check the target's Event Viewer > Security for 4625 logon-failure events (sub-status codes identify bad password vs. untrusted domain vs. restricted admin) and involve the identity team.

## Escalation
- Network team: port 3389 unreachable (Test-NetConnection fails) from some or all sources.
- Identity team: domain auth failures across multiple users, 4625 sub-status indicating trust/replication problems.

## References
- General Remote Desktop connection troubleshooting (listener status, protocol checks): https://learn.microsoft.com/en-us/troubleshoot/windows-server/remote/rdp-error-general-troubleshooting
- "Your Credentials Did Not Work" — community-confirmed PIN/password and Hello-only-sign-in behaviors: https://learn.microsoft.com/en-us/answers/questions/2187488/remote-desktop-your-credentials-did-not-work
