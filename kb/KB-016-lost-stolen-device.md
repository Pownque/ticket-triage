---
id: KB-016
title: Lost or stolen device — response & remote wipe
category: security
tags: lost, stolen, laptop, phone, remote wipe, intune, lock, incident, data protection
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). Our asset/insurance and law-enforcement steps are internal — placeholders marked for review.

## Symptoms
- User reports a company laptop/phone/tablet lost or stolen (commute, rideshare, conference, airport, break-in).
- Device reported missing for an unknown period, or stolen with the user nearby.
- Personal device with company data (BYOD) lost.

## Likely causes
n/a — this is an incident-response runbook, not a fault triage.

## Resolution steps
**Act in this order — the first two steps matter more than the wipe:**
1. **Protect the identity first (works even if the device is never found):** reset the user's password (KB-001) and, if there is any doubt about session persistence, Revoke sessions + Require re-register MFA (KB-002). A stolen device with a revoked, re-registered identity is far less dangerous than a wiped one with valid sessions.
2. **Gather incident facts for the ticket:** what device (model/serial/asset tag), when and where it was last seen, whether it was locked/left logged in, what data/accounts were accessible on it, police report filed? (file per our internal policy — placeholder for review).
3. **Locate if possible:** if the device is a company-managed Windows device with Find my device/Intune enrollment, check location via the Intune admin center (Devices > device > Locate) before wiping — location data can matter for recovery or police.
4. **Wipe decision:**
   - Company-owned device, recovery not expected: Intune admin center > Devices > All devices > select device > **Remove data > Wipe**. For lost/stolen scenarios Microsoft documents the enhanced option **"Wipe device, and continue to wipe even if device loses power"** (overwrites free space so files can't be recovered; note the documented caveat that it can prevent some devices from booting again — acceptable for corporate devices not expected back). The wipe executes when the device next checks in online — set expectations accordingly.
   - Employee's personal phone with company data: use **Retire / Remove company data** (removes company apps, email profiles, settings; leaves personal data), NOT a full wipe.
   - Not enrolled in Intune: use the consumer tools on the signed-in account where available (Apple: iCloud Find Devices; Android: google.com/android/find — device needs power + connection; Windows consumer Find my device can locate/lock but not erase — erase requires management enrollment, which is why encryption + enrollment matters at provisioning).
5. **Verify and record:** confirm the wipe command status in Intune (command execution history), note the wipe time on the asset record, and confirm with the user that access to company services from that device is dead (password reset + session revoke already done in step 1).
6. **Replace the user:** issue a loaner/replacement per our hardware procedure (see KB-019 for peripheral/equipment requests) so the user is not blocked; enroll and image the replacement per onboarding standards (KB-018).
7. **Data-breach assessment:** if the device held sensitive/regulated data or was unlocked at time of loss, loop in the security/compliance lead per our incident-response policy (placeholder — confirm our escalation path and any notification obligations).

## Escalation
- Security team: any theft (criminal), devices with privileged access or sensitive data, or unclear containment.
- Manager/HR + facilities: building/vehicle break-in context; police report coordination (internal policy — placeholder).

## References
- Wipe devices with Microsoft Intune (wipe options incl. continue-wipe-even-if-power-lost for lost/stolen; Retire for personal): https://learn.microsoft.com/en-us/intune/intune-service/remote-actions/device-wipe
- Remote device actions overview (when remote actions are useful — lost/stolen scenario): https://learn.microsoft.com/en-us/intune/intune-service/remote-actions
- Consumer find/lock tools context (Find my device, iCloud, Google Find Hub — what each can and cannot do): https://www.managednerds.tech/blog/understanding-remote-wipe
