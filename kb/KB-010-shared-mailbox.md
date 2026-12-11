---
id: KB-010
title: Shared mailbox access & delegation
category: email-calendar
tags: shared mailbox, full access, send as, delegate, permissions, automapping, outlook
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- User needs access to a team/role mailbox (info@, helpdesk@, dept@) or says "the shared mailbox isn't in my Outlook".
- User can open a shared mailbox but cannot send from it ("Send As" missing).
- Access was granted but the mailbox does not appear automatically in Outlook.

## Likely causes
- Full Access and/or Send As permissions not granted (they are separate — both are required for normal shared-mailbox operation).
- Permissions granted to a security GROUP: automapping does not work for groups, so the mailbox will not appear automatically; the user must add it manually.
- Automapping disabled on the mailbox, or Outlook not restarted after the grant.
- User expects direct sign-in: shared mailboxes have no username/password and can never be logged into directly.

## Resolution steps
1. Confirm the request is approved and identify exactly what is needed: open/read only (Full Access), send as the shared address (Send As), or "John on behalf of X" (Send on Behalf — EAC cannot grant this for shared mailboxes; it requires `Set-Mailbox` with GrantSendonBehalf).
2. Admin grant (Exchange admin center): Recipients > Mailboxes > select the shared mailbox > Edit > Mailbox permissions > Manage mailbox delegation > Add the USER (explicitly, not via group, if automapping is wanted) with Full Access and/or Send As > Save.
   PowerShell equivalent: `Add-MailboxPermission -Identity "Mailbox" -User <User> -AccessRights FullAccess -InheritanceType All` (plus `Add-RecipientPermission ... -AccessRights SendAs` for sending).
3. Automapping: when Full Access is granted to an individual user, Autodiscover auto-maps the mailbox into their Outlook — but only after Outlook restarts. Tell the user to fully quit and restart Outlook; the mailbox appears under their own.
4. If access was granted via a security group (automapping won't fire), have the user add the mailbox manually. Classic Outlook for Windows: File > Account Settings > Account Settings > Email tab > select the account > Change > More Settings > Advanced tab > under **Mailboxes** click Add > select the shared mailbox > OK. (Outlook on the web shows permitted shared mailboxes automatically in the folder pane.) Confirm our standard user instruction before publishing.
5. If the mailbox still does not appear after restart + explicit grant: check automapping was not disabled (`-AutoMapping $false`), then remove and re-add Full Access with automapping enabled:
   `Remove-MailboxPermission -Identity <Mailbox> -User <User> -AccessRights FullAccess`
   `Add-MailboxPermission -Identity <Mailbox> -User <User> -AccessRights FullAccess -InheritanceType All`
6. Send-as not working after grant: Send As propagation can take time (up to an hour or more in some tenants); verify the permission exists in EAC before escalating.
7. Close the loop with the user: have them confirm they can (a) see the mailbox, (b) read mail in it, and (c) send a test message that appears from the shared address.

## Escalation
- Mail/messaging team: permissions verified correct in EAC but automapping fails tenant-wide; Send on Behalf requests; shared mailbox exceeds size limits or needs creation (creation itself: EAC > Recipients > Mailboxes > Add a shared mailbox).

## References
- Shared mailboxes (concept: Full Access vs Send As vs Send on Behalf; no direct sign-in): https://learn.microsoft.com/en-us/exchange/collaboration/shared-mailboxes/shared-mailboxes
- Create a shared mailbox + manage delegation + automapping behavior: https://learn.microsoft.com/en-us/microsoft-365/admin/email/create-a-shared-mailbox
- Manage permissions for recipients in Exchange Online (Add-MailboxPermission / Remove-MailboxPermission, automapping caveats): https://learn.microsoft.com/en-us/exchange/recipients-in-exchange-online/manage-permissions-for-recipients
- Remove automapping for a shared mailbox: https://learn.microsoft.com/en-us/microsoft-365-apps/outlook/profiles-and-accounts/remove-automapping-for-shared-mailbox
