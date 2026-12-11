---
id: KB-009
title: Email not sending / not receiving — NDR & delivery troubleshooting
category: email-calendar
tags: email, ndn, ndr, bounce, not delivered, mail flow, message trace, 550
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- Sent mail bounces back with a non-delivery report (NDR / "undeliverable" / bounce message).
- Expected mail never arrives; sender gets no error, recipient sees nothing.
- Specific external domains always bounce (e.g., 550 errors); internal mail fine.

## Likely causes
- Typo in the recipient address (the most common cause, per Microsoft).
- Recipient's mailbox full or throttling the sender (432 4.3.2 "recipient thread limit exceeded").
- Organization blocked the recipient/domain via Tenant Allow/Block List (550 5.7.703).
- Sending limits / spam-threshold blocks on the tenant (550 5.7.705) or low-reputation source IP (550 5.7.708).
- Message filtered/quarantined in transit (check quarantine and junk).
- Recipient's own org rejected the message (authentication/SPF/DKIM/DMARC failure on our sending side).

## Resolution steps
1. Get the FULL bounce: ask the user to forward the NDR as an attachment or copy the entire diagnostic section — the error code and the rejecting server name are what matter. A screenshot of the first line is not enough.
2. Check the recipient address for typos first (displayName vs. actual address; look at the `To` header in the NDR).
3. Read the enhanced status code in the NDR: 4.x.x = temporary (retry/watch), 5.x.x = permanent (something must change). Common ones:
   - 550 5.7.703 — blocked by our own Tenant Allow/Block List (only an email admin can change this).
   - 550 5.7.705 — tenant exceeded spam/bulk threshold (often a compromised account or connector; escalate).
   - 550 5.7.708 — sending from a low-reputation IP (common on new/trial tenants).
   - 432 4.3.2 — recipient throttling; wait and resend.
4. Admin-side verification (email admin): run the **email delivery troubleshooter** (Diag: Troubleshoot Email Delivery in the Microsoft 365 admin center, https://aka.ms/PillarEmailDelivery) or the **NDR diagnostics** (https://aka.ms/PillarEmailNDR) with the sender/recipient and error code.
5. Use **message trace** for anything that "just didn't arrive": Exchange admin center > Mail flow > Message trace (or `Get-MessageTraceV2`), scoped to the send window, sender, and recipient. Statuses: Delivered / Failed / Expanded / Quarantined / Filtered as spam — each points somewhere different. Message trace retains 90 days, queried 10 days at a time.
6. If trace shows Delivered but the user has nothing: check the recipient's Junk Email folder and the org quarantine (https://security.microsoft.com > Email & collaboration > Review), and whether a transport rule moved it.
7. If the rejecting server belongs to the recipient's organization: the fix is on their side, or our messages fail their authentication — check our SPF/DKIM/DMARC records and whether the user's mail routes through an unexpected connector.

## Escalation
- Mail/messaging team: 550 5.7.705/5.7.708 tenant-level blocks, message trace showing Failed with unknown causes, suspected compromised account generating bulk mail, or persistent cross-org delivery failures.

## References
- Email nondelivery reports (NDRs) and SMTP errors in Exchange Online (code table, NDR anatomy): https://learn.microsoft.com/en-us/exchange/troubleshoot/email-delivery/ndr/non-delivery-reports-in-exchange-online
- Find and fix email delivery issues as a Microsoft 365 admin (delivery troubleshooter, message trace): https://learn.microsoft.com/en-us/troubleshoot/exchange/email-delivery/email-delivery-issues
- Fix NDR error codes 550 5.7.703 / 5.7.705 / 5.7.708 / 5.7.750: https://learn.microsoft.com/en-us/troubleshoot/exchange/email-delivery/ndr/fix-error-codes-550-5-7-703-550-5-7-705-550-5-7-708-550-5-7-750
