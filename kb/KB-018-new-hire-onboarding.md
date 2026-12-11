---
id: KB-018
title: New hire onboarding & provisioning checklist
category: facilities-other
tags: onboarding, new hire, provisioning, day one, setup, account, laptop, access
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). PROCESS ARTICLE: steps 5-8 reflect industry-standard checklists (cited), but our tenant specifics (groups, license SKUs, imaging standard, approval chain) must be filled in by IT before publishing — flagged inline.

## Symptoms
- New-hire ticket or onboarding request: HR/manager announces a start date; IT must deliver a working device + accounts by day one.
- Day-one failures: laptop not ready, license missing, MFA enrollment loops, access denied to core apps.

## Likely causes
- Onboarding started too late (hardware lead time is the classic day-one killer).
- Access copied from a colleague's account instead of built from the role (over/under-provisioning).
- Provisioning treated as proof of access — an account can exist while access is still blocked by missing group membership; only a real sign-in test proves it.

## Resolution steps (gate-based — each stage completes when its conditions are confirmed, not when the calendar says)
1. **Intake (as soon as HR confirms the start date):** confirm in writing — legal name, display name, role, department, manager, start date/time zone, location (onsite/remote/hybrid), employment type, hardware needs, accessibility needs, any compliance needs (privileged access, restricted data). No accounts from hallway conversations.
2. **Role-based access plan:** list the applications, resources, and permissions the ROLE needs (email, chat, file shares, LOB apps, VPN if remote, printers/badge). Build group membership from the role — never copy another employee's access. Raise LOB application requests early: those are the ones that take days.
3. **Hardware (start −10 days):** order/allocate laptop + peripherals; record serial against the person in the asset system. Build and enroll the device from the gold image before it ships or is collected: MDM/Intune enrollment, disk encryption verified, endpoint protection installed and reporting, required apps deployed. Remote hires: ship early enough that delivery tracking is not the onboarding plan.
4. **Identity & licensing (start −5):** create the account in the identity provider from the standard template (consistent usernames/groups/policies); set department/manager/title/location attributes; assign the licenses the role needs — CHECK a license is actually free before the start date, not on the morning; enable mailbox; add role-based groups.
5. **Credentials handover:** decide how first sign-in + MFA enrollment will be delivered securely. Never send a device and its password together — temporary credentials go through a separate trusted channel, changed at first login. (Our specific flow — Temporary Access Pass vs. helpdesk call — is a tenant decision: PLACEHOLDER for review.)
6. **Day one, with the user present (not emailed at them):** first login + password change; MFA enrollment with a strong factor (number-matching authenticator minimum; phishing-resistant key for admin/finance roles); test sign-in to email, chat, file shares, VPN, and every core app WHILE you are still there — fix missing access on the spot; hand over the device against its recorded serial; show them how to raise a ticket and where self-help lives; assign security-awareness training due in week 1.
7. **Close the onboarding ticket only when verified:** the employee has signed in, completed MFA, and confirmed access to every system they need — provisioning ≠ verified access.
8. **First week / day 30:** day 5-10 check-in for outstanding access gaps; day-30 access review with the manager (remove temporary/unused access, confirm the rest matches the role); document everything issued (assets, access, approvals, expiry dates) for audit and offboarding.

## Escalation
- Manager/HR: access approvals that are blocking day one; role/access ambiguity.
- Identity team: license shortages at scale, provisioning automation requests, privileged-role onboarding (PIM activation flow).

## References
- A guide to the new employee IT onboarding process (gate framework; verified-not-provisioned principle): https://atera.com/blog/it-onboarding-process
- New Hire IT Onboarding Checklist Template (before/day-one/first-week structure): https://vertask.com/customer/templates/it-onboarding-checklist
- New Employee IT Onboarding Checklist 2026 (intake fields, device prep, role-based access, testing as the user): https://thisisanitsupportgroup.com/blog/new-employee-it-onboarding-checklist-2026
- IT Onboarding Checklist for New Employees (timeline table; least privilege; credentials-separate-from-device): https://newployee.com/blog/it-onboarding-checklist-for-new-employees
