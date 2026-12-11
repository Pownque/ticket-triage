---
id: KB-017
title: Disk full / low storage — safe cleanup
category: software
tags: disk full, storage, cleanup, storage sense, disk cleanup, space, windows update failed
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11).

## Symptoms
- "Low disk space" warnings; Windows refuses updates ("Free up space for Windows updates").
- Apps crash or can't save; system feels sluggish; OneDrive/sync stops.
- Settings > System > Storage shows a category eating the drive (usually Apps, Temporary files, or Documents).

## Likely causes
- Accumulated temporary files, Windows Update leftovers (Windows.old, update cache), Recycle Bin never emptied.
- Large downloads/ISOs/media folders never cleaned.
- Growth from sync clients, browser caches, or app logs.
- Genuinely small drive for the user's workload (capacity planning issue, not a cleanup issue).

## Resolution steps
1. Look before you sweep: Settings > System > Storage — note which category is largest (Apps / Temporary files / Documents / Other). This decides what is safe to delete versus what needs a conversation with the user.
2. Run **Cleanup recommendations** (Settings > System > Storage > Cleanup recommendations) and review the suggestions — Windows groups them by safety (downloads, temp files, app leftovers).
3. Run **Disk Cleanup** for the system-level sweep: Start > Disk Cleanup (or drive Properties > General > Disk Cleanup) > Clean up system files — this is where Windows Update cleanup, Delivery Optimization files, previous Windows installations (Windows.old), and temp files live. Removing Windows.old is usually the single biggest safe win and is required for many feature updates.
4. Turn on **Storage Sense** (Settings > System > Storage > Storage Sense) so temp files and Recycle Bin are cleaned automatically going forward — prevents the repeat ticket.
5. User-data cleanup (NEVER delete without asking the user): Downloads folder duplicates, old ISOs, video projects, email attachments. Offer to walk through the top space consumers (Settings > Storage shows per-folder breakdown in some builds; or a directory-size view) rather than sweeping.
6. If a specific app is the hog (category "Apps"): uninstall unused apps (Settings > Apps), or clear that app's cache/logs if it's a known grower (browser caches, team-visitor logs — confirm before deleting anything inside AppData).
7. Verify: re-check Settings > Storage after cleanup; if Windows Update was blocked on space, retry the update.
8. If the drive is legitimately too small for the workload (cleanup frees <10% and user data is the bulk): this is a capacity conversation — options are cloud/offload (OneDrive Files On-Demand), an external drive, or a larger drive per hardware procedure. Log it as a request rather than forcing deletions.

## Escalation
- Endpoint/imaging team: system-reserved space growing abnormally (component store bloat — `DISM /Online /Cleanup-Image /StartComponentCleanup` as the deeper sweep), or devices repeatedly hitting capacity (fleet capacity review).
- Do NOT delete anything in `C:\Windows` manually or empty user folders without explicit user confirmation — data loss on a service desk ticket is unrecoverable and reportable.

## References
- Free up drive space in Windows (Storage Sense, Cleanup recommendations, Disk Cleanup): https://support.microsoft.com/en-us/windows/experience/storage-filemanagement/free-up-drive-space-in-windows
- Free up space for Windows updates: https://support.microsoft.com/en-us/windows/deployment/updates-lifecycle/free-up-space-for-windows-updates
- Manage drive space with Storage Sense: https://support.microsoft.com/en-us/windows/experience/storage-filemanagement/manage-drive-space-with-storage-sense
- How to free up disk space (Dell KB — system files, restore points): https://www.dell.com/support/kbdoc/en-us/000133190/how-to-free-up-disk-space-in-microsoft-windows
