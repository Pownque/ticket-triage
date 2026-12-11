---
id: KB-004
title: Windows Hello PIN unavailable or not working
category: access-credentials
tags: pin, windows hello, ngc, tpm, biometrics, fingerprint, face, sign-in options
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). Steps 4-5 include community-documented procedures (Microsoft Q&A) — flagged inline; confirm against our device-management policy before publishing.

## Symptoms
- PIN (Windows Hello) option is greyed out or says "This option is currently unavailable".
- "Something happened and your PIN isn't available. Set up your PIN to try again."
- Fingerprint / face recognition missing or failing; started after a Windows update, reinstall, or BIOS/firmware change.

## Likely causes
- Corrupted local PIN data (NGC folder) after an update or profile change.
- Device still linked to a stale work/school account, or Windows Hello for Business policy expects an organization that is no longer there.
- TPM state changed by BIOS/Secure Boot/firmware updates.
- Booted into diagnostic startup mode (disables services PIN setup needs).
- Transient errors during PIN creation (several documented hex codes resolve on retry).

## Resolution steps
1. At the sign-in screen choose **Sign-in options** > password icon, and sign in with the account password first.
2. Go to Settings > Accounts > Sign-in options > PIN (Windows Hello): use **Remove** if offered, then set up the PIN again; or use **I forgot my PIN** / **Fix me** and complete the verification prompts. Many transient creation errors (0x80090036 user-canceled, token errors) clear on a retry after sign-out/sign-in or reboot.
3. If the PIN option stays unavailable: check Settings > Accounts > **Access work or school** — if a stale organization account is listed, disconnect it, restart, and re-check the PIN options.
4. If still broken and the device is backed up (and the **BitLocker recovery key is confirmed accessible** — do this before any TPM work): reset the local PIN data by clearing the NGC folder contents at `C:\Windows\ServiceProfiles\LocalService\AppData\Local\Microsoft\NGC` from a recovery-command-prompt (WinRE: Shift+Restart > Troubleshoot > Advanced > Command Prompt, using the built-in Administrator), then restart and set up the PIN again. *Community-documented procedure (Microsoft Q&A) — verify against our imaging/endpoint policy.*
5. Last resort for PIN-unavailable immediately after a BIOS/TPM change: clear the TPM from BIOS/UEFI (Security/Advanced > TPM 2.0 / Intel PTT > Clear TPM), sign in with password, recreate the PIN. Alternatively **Reset this PC > Keep my files**, or a new local profile. *BitLocker recovery key must be on hand first.*
6. If a specific error code appears during PIN creation, look it up in Microsoft's Hello error table — several have listed mitigations (retry, sign out/in, unjoin/rejoin the organization).

## Escalation
- Escalate to the endpoint team when: the PIN is unavailable for many users after the same update (policy/driver regression), a domain-joined device fails WHfB provisioning (check Use Windows Hello for Business policy + convenience PIN GPO), or TPM errors persist across resets (possible hardware).

## References
- Windows Hello errors during PIN creation (error-code table + mitigations): https://learn.microsoft.com/en-us/windows/security/identity-protection/hello-for-business/hello-errors-during-pin-creation
- Change or reset your PIN in Windows: https://support.microsoft.com/windows/security/change-or-reset-your-pin-in-windows
- Community-documented recovery flows (NGC reset, TPM clear, work-account disconnect) — Microsoft Q&A threads: https://learn.microsoft.com/answers/questions/5792359/windows-11-unable-to-set-up-windows-hello-pin and https://learn.microsoft.com/answers/questions/6092420/reset-hello-windows-pin
