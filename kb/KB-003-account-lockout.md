---
id: KB-003
title: Account lockout diagnosis & unlock
category: access-credentials
tags: lockout, locked out, account, 4740, bad password, unlock, domain
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- "Your account is locked. Contact your system administrator." at sign-in (Windows, ODU, or app).
- Account unlocks, then locks again minutes later — recurring lockouts.
- User insists they did not mistype their password.

## Likely causes
- A stale saved credential retrying an old password: mapped network drives, phone/tablet mail or Wi-Fi profiles, scheduled tasks, services, or a second device the user forgot.
- Password was changed elsewhere (e.g., phone) and the old password is still cached on other devices.
- Someone else (or a brute-force attempt) guessing the password.
- Sync lag between on-premises AD and Entra ID right after a password change.

## Resolution steps
1. Verify identity per IT policy, then unlock the account (Entra admin center / AD Users and Computers > account properties > Unlock).
2. Ask the user to change their password once unlocked — this breaks the loop if a stale credential is causing repeat bad-password attempts (a new password is not cached anywhere as the old one).
3. If lockouts recur after the unlock: find the source. On domain controllers, look for **Event ID 4740 (account lockout)** and read the **Caller Computer Name** field — that identifies the machine sending bad credentials. Correlate with **4625 (failed logon)** / **4776** events at the same timestamp to identify the service or source. In Entra ID, check sign-in logs for the lockout event and the credential type used.
4. On the identified machine/device, find what is storing the old credential: Credential Manager, mapped drives, saved Wi-Fi, mail apps, scheduled tasks, or a service account logon. Update or remove it.
5. If the Caller Computer Name is empty in 4740 events, the lockout may originate from a domain controller that did not record it — check other DCs' security logs and Entra sign-in logs for the same window.
6. Have the user sign in again on all their devices with the current password; confirm no further lockouts within the lockout-threshold window before closing.

## Escalation
- Escalate to the identity/security team when: lockouts come from an unknown or unmanaged machine, the pattern looks like a password-guessing attack (many distinct sources, off-hours), or a privileged/service account is involved.

## References
- Troubleshoot account lockout problems (Microsoft Entra Domain Services — 4740/4776 event analysis): https://learn.microsoft.com/en-us/entra/identity/domain-services/troubleshoot-account-lockout
- Tracing bad-password attempts / Event 4740 Caller Computer Name (Microsoft Q&A): https://learn.microsoft.com/en-us/answers/questions/6006333/how-to-trace-bad-password-attempts
