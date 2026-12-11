---
id: KB-001
title: Password reset & self-service password reset (SSPR)
category: access-credentials
tags: password, reset, forgotten, lockout, self-service, ssp, account, sign-in
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). Every step below traces to the cited sources; identity-verification wording is a placeholder for our own policy (see Escalation).

## Symptoms
- User cannot sign in: "incorrect password", locked out, or password forgotten.
- User tried the self-service portal and it rejected them or offered no reset options.
- Repeated failed sign-in attempts; account may now be locked (see KB-003 if lockout is the blocker rather than a forgotten password).

## Likely causes
- Forgotten password (most common cause of this ticket type).
- Account locked after too many failed attempts.
- User never registered for self-service password reset (SSPR), or their registered methods are stale (old phone, deleted authenticator).
- Password is managed on-premises (federated / pass-through auth / hash sync) and SSPR writeback is not configured — self-service reset cannot work for that account.

## Resolution steps
1. Verify the user's identity per IT policy before any reset (manager callback or approved identity check). Treat verification failure as a possible social-engineering attempt — report per KB-016.
2. If the user is registered for SSPR, direct them to the SSPR portal (https://aka.ms/sspr) to change or reset their own password — no admin action needed.
3. If the user has never registered: send them to https://aka.ms/ssprsetup to register authentication methods first; the reset options they see depend on the methods IT enables in policy.
4. If the portal shows no options or fails: check the user in the Microsoft Entra admin center (Users > user > Authentication methods / password reset settings) — confirm SSPR is enabled for the user and that enough methods are registered to satisfy the reset policy.
5. Note the lockout guard: a user who fails identity verification 5 times within 24 hours is locked out of reset for 24 hours — do not keep hammering the portal; go to admin reset instead.
6. If the password is managed on-premises and SSPR writeback is not deployed, the user must be reset by the helpdesk/admin — tell them self-service will not work for their account.
7. After any admin reset: issue a temporary password that must be changed at next sign-in, and remind the user that cached credentials on phones/other devices will prompt again.

## Escalation
- Escalate to the identity team when: SSPR is enabled and methods are registered but the reset still fails; multiple users report the same portal failure; or a privileged account needs a reset (follow privileged-access procedure).
- Never complete a reset without identity verification — this is the #1 helpdesk social-engineering vector.

## References
- Self-service password reset deep dive — Microsoft Entra ID: https://learn.microsoft.com/en-us/entra/identity/authentication/concept-sspr-howitworks
- SSPR FAQ (registration portal, 5-failed-verifications lockout, writeback behavior): https://learn.microsoft.com/en-us/entra/identity/authentication/passwords-faq
