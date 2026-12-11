---
id: KB-002
title: MFA reset & new device enrollment
category: access-credentials
tags: mfa, multifactor, authenticator, phone, new device, re-register, verification code, 2fa
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- User cannot complete multi-factor authentication: no prompt on their phone, code rejected, or "your sign-in attempt was blocked".
- User got a new phone / wiped their old one / uninstalled Microsoft Authenticator and is locked out of everything.
- Error like "You cannot have more than 5 hardware tokens or authenticator apps" when trying to add a device.

## Likely causes
- MFA method registered to a device the user no longer has (lost, replaced, factory-reset phone).
- Authenticator app data not backed up / not migrated to the new phone.
- User hit the 5-device authenticator-app limit (old devices never removed).
- Time skew or notifications blocked in the authenticator app.

## Resolution steps
1. Verify identity per IT policy before changing any MFA settings (same verification standard as password resets — KB-001 step 1).
2. If the user still has access to their registered method: have them manage it themselves at https://aka.ms/mysecurityinfo (add/change phone, re-add authenticator) — no admin action needed.
3. If the method is lost (phone gone/stolen, app data wiped): an admin with at least Authentication Administrator role goes to Entra admin center > Users > user > Authentication methods and selects **Require re-register MFA**. This deactivates hardware OATH tokens and deletes phone numbers, Microsoft Authenticator apps, and software OATH tokens; the user is prompted to set up a new method at next sign-in.
4. Optionally also select **Revoke sessions** for that user — invalidates refresh tokens and forces reauthentication across active sessions/applications. Do this when compromise is suspected, not just for a lost phone.
5. If the user sees the 5-device limit error: they must delete old sign-in methods at https://aka.ms/mysecurityinfo. If deletion of a passwordless method is blocked, they first add another two-factor method (phone call/SMS), then delete. If the user is not allowed to delete methods, an admin must run Require re-register MFA first.
6. On the user's new phone: install Microsoft Authenticator, sign in with their work/school account, approve the number-matching prompt. Verify the test notification succeeds before closing the ticket.
7. If the MFA app was deleted and no admin action is possible in our tenant, follow the support path in the cited Q&A: product/admin support must reset MFA for the affected user.

## Escalation
- Escalate to the identity team when: Require re-register MFA + session revoke still leaves the user unable to authenticate; the locked user is the tenant's only Global Administrator (tenant-lockout scenario — requires Microsoft support engagement); or MFA reset is requested for a privileged account outside normal verification.

## References
- Manage user authentication methods for Microsoft Entra MFA (Require re-register MFA, Revoke sessions, admin steps): https://learn.microsoft.com/en-us/entra/identity/authentication/howto-mfa-userdevicesettings
- MFA fails because five registered devices use authenticator apps (5-device limit, deletion procedure): https://learn.microsoft.com/en-us/troubleshoot/entra/entra-id/mfa/cant-set-up-mfa-five-devices-registered
