---
id: KB-008
title: Outlook profile corruption / OST rebuild / "Cannot open the Outlook window"
category: email-calendar
tags: outlook, ost, pst, profile, corrupted, cannot start, scanpst, sync errors
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- "Cannot start Microsoft Outlook. Cannot open the Outlook window."
- Outlook starts but sync errors appear; "Terminated in error" entries in Sync Issues log files.
- Outlook prompts to repair/scan data files on launch, or mailbox shows stale/missing mail locally while OWA is fine.

## Likely causes
- Corrupted Outlook profile (settings + account configuration).
- Corrupted local cache file (.ost) — commonly after crashes, disk issues, or profile changes; Microsoft notes the cause of OST corruption "has never been determined".
- Corrupted .pst data file (for POP/legacy or archive stores).
- Add-ins crashing Outlook at startup (test in safe mode first).

## Resolution steps
1. Rule out add-ins first: start Outlook in safe mode (`outlook.exe /safe`). If it runs clean, disable add-ins one at a time (File > Options > Add-ins > COM Add-ins > Go) to find the culprit.
2. Repair the data file: exit Outlook, run the Inbox Repair tool **scanpst.exe** against the .pst/.ost (location varies by version; see the repair article in References). For .ost specifically, Microsoft's recommended fix is often simpler — step 3.
3. Rebuild the OST (cached Exchange/M365 mode): close Outlook completely, note the .ost path (File > Account Settings > Account Settings > Data Files), delete (or rename) the .ost file, restart Outlook — it recreates a fresh cache and resyncs from the server. Mail on the server is unaffected; a long resync follows.
4. If the OST rebuild fails or the profile itself is corrupt, create a new Outlook profile: Control Panel > Mail (Mail (Microsoft Outlook) item) > Show Profiles > Add — name it, configure the account, then set "Always use this profile" to the new one and launch Outlook. If the new profile works, the old profile was the problem.
5. Verify by comparison: sign into Outlook on the web (OWA). If OWA shows complete, correct mail while desktop Outlook misbehaves, the problem is local (profile/cache), not the mailbox — continue with steps 3-4 rather than touching the server side.
6. Before removing any old profile, back up its data files — removing a profile deletes locally cached content.

## Escalation
- Escalate to the mail/messaging team when: the new profile also fails (points at account/server-side issues — credential or mailbox problems must be fixed first), multiple users on the same terminal server report profile corruption, or mailbox-level corruption is suspected (recovery needed).

## References
- Terminated in error found in Sync Issues log files (OST corruption — delete/recreate OST, create new profile): https://learn.microsoft.com/en-us/troubleshoot/outlook/performance/terminated-in-error-found-in-sync-issues-log-files
- Repair Outlook data files (.pst and .ost) — scanpst.exe: https://support.microsoft.com/en-us/office/repair-outlook-data-files-pst-and-ost-25663bc3-11ec-4412-86c4-60458afc5253
- Create an Outlook profile: https://support.microsoft.com/en-us/office/create-an-outlook-profile-f544c1ba-3352-4b3b-be0b-8d42a540459d
- Cannot open the Outlook Window (profile-corruption diagnosis flow): https://support.microsoft.com/en-us/outlook/i-can-t-start-microsoft-outlook-or-receive-the-error-cannot-start-microsoft-outlook-cannot-open-the
