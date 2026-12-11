---
id: KB-015
title: Phishing & suspicious email — user reporting procedure
category: security
tags: phishing, suspicious email, report, malware, link, attachment, social engineering, spear phishing
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). Reporting-mailbox address and quarantine-review steps reference our tenant config — confirm before publishing.

## Symptoms
- User received an email that looks suspicious: unexpected invoice/MFA prompt/package delivery/account-verification request, urgent language, generic greeting, mismatched sender address, or links/attachments they didn't expect.
- User already clicked a link or entered credentials and now reports it.
- Multiple users report the same message (mass phishing campaign).

## Likely causes
- Phishing (targeted or mass), spoofed sender, credential-harvesting page, malware attachment, or business-email compromise (BEC) attempt.

## Resolution steps
**If the user has only RECEIVED the message (has not clicked/entered anything):**
1. Tell the user NOT to click links, open attachments, reply, or forward it to colleagues — forwarding spreads it and can trip safety filters.
2. Report via the Outlook **Report** button: select the message > Report > **Report phishing** (or the Report Message add-in > Report Phishing). This sends the message to our reporting mailbox/Microsoft per tenant config and deletes it from the user's mailbox. In Outlook on the web and mobile the same Report option exists (mobile: long-press or the ... menu).
3. If the Report button is missing: install/enable the Report Message add-in path from the admin's user-submission settings, or as an interim step forward the message **as an attachment** to the security reporting address (never inline — inline forwarding breaks auth headers and can auto-click remote images).
4. Log the report in the ticket with: sender address, subject, time received, and whether others got it too.

**If the user CLICKED a link, entered credentials, or opened an attachment:**
5. Treat as a potential incident — move to incident steps immediately:
   a. Have the user sign out of sessions if credentials were entered, then reset the password (KB-001) and re-check MFA methods (KB-002) — do this even if the reset "succeeds", because stolen sessions may persist.
   b. Admin: **Revoke sessions** for the user (Entra admin center > user > Authentication methods > Revoke sessions) to kill active refresh tokens.
   c. If an attachment was opened: disconnect the machine from the network (pull cable / disable Wi-Fi / unplug docking Ethernet) but do NOT power off — preserve state for investigation.
6. Escalate to the security team immediately with the ticket number, the reported message (as attachment), user actions taken, and endpoint identity. Security owns containment: tenant allow/block, mailbox-rule search for exfiltration rules, defender hunt, and forced password resets at scale if a campaign is confirmed.
7. For a confirmed campaign (multiple reporters): note the common sender/subject pattern so security can quarantine tenant-wide and communicate to staff.

## Escalation
- Security team: ANY credential submission or attachment execution (step 5-6); suspected BEC (impersonating an executive/finance, wire-request language); messages that bypassed filters and reached multiple inboxes.
- Do not attempt deep malware analysis at the service desk — preserve and hand off.

## References
- Report phishing and suspicious emails in Outlook (built-in Report button, report behaviors, user-submission settings): https://learn.microsoft.com/en-us/defender-office-365/submissions-outlook-report-messages
- Report Message add-in (AppSource listing — install/availability): https://appsource.microsoft.com/en-us/product/office/wa104381180
- Example user-facing report procedures (university IT — pattern reference): https://itssc.rpi.edu/hc/en-us/articles/15784053174797-Report-Suspicious-Message-to-Microsoft-from-Outlook-using-Report-Message
