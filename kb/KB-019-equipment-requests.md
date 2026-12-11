---
id: KB-019
title: Equipment & peripheral requests (loaner, monitor, dock, headset)
category: facilities-other
tags: loaner, equipment, peripherals, monitor request, dock request, hardware request, replacement
version: 1
---

> Status: draft — pending IT review (agent-researched 2026-12-11). PROCESS ARTICLE: catalog items, approval chain, and loaner pool rules are internal — placeholders marked for review.

## Symptoms
- User requests hardware: loaner laptop (own device in repair / lost per KB-016), second monitor, docking station, headset, keyboard/mouse, charger, or phone.
- A device failed diagnostics and needs replacement (KB-011 battery, KB-013 dock/monitor isolation results).
- New hire needs peripherals beyond the base kit (KB-018 step 3).

## Likely causes
n/a — service-request runbook.

## Resolution steps
1. Classify the request: **replacement** (existing asset failed — link the failure ticket/diagnostics result), **loaner** (temporary — user's device in repair or lost, with a return date), **new/upgrade** (role need beyond base kit — needs manager approval), or **accessory/consumable** (charger, cable, headset — lowest friction).
2. Check the base kit and catalog first: what does the standard role kit already include? (PLACEHOLDER — publish our catalog + what each role gets.) Is the requested item actually in stock / in the loaner pool?
3. Approvals: accessory/consumable → team lead; upgrade/new item → manager + budget owner; loaner → IT lead (track the return date on the ticket). Privileged or special hardware (docks capable of driving 2+ displays, high-wattage chargers) → confirm laptop compatibility first (USB-C Alt Mode / Thunderbolt per KB-013 step 7 — a dock the laptop can't drive is a wasted order).
4. Fulfillment:
   - Loaner: pull from the loaner pool, wipe/reimage to standard if it held other user data, enroll per device standard, record serial + assigned user + EXPECTED RETURN in the asset system, set a ticket reminder for the return date.
   - Replacement: process the failed asset per disposal/warranty procedure (warranty check first — vendor repair may cover it; Dell/HP/Lenovo all run service tags/serials through their support portals), ship or hand over, record the new serial against the user.
   - Peripherals: ship to the user's work location (remote hires: address from HR intake), include the compatibility note where relevant.
5. Verify with the user: device arrives, signs in / pairs correctly, and (for loaners) they know the return window. Close the ticket only after confirmation.
6. Asset hygiene: every item that leaves the stockroom is recorded against a person with a serial — this is what makes KB-016 (lost device) and offboarding recoverable.

## Escalation
- Procurement/budget: items outside the catalog or bulk requests.
- IT lead: loaner-pool exhaustion, repeated failures of the same model (fleet quality issue — worth a vendor conversation), compatibility disputes (user wants a dock the laptop cannot drive).

## References
- PROCESS ARTICLE — industry pattern references (no vendor documentation exists for internal loaner pools; steps reflect common IT asset practice):
  - New Hire IT Onboarding Checklist (asset recording: "record the serial against the person so ownership is traceable"): https://thisisanitsupportgroup.com/blog/new-employee-it-onboarding-checklist-2026
  - New Hire IT Onboarding Checklist Template (hardware allocation + enrollment ordering): https://vertask.com/customer/templates/it-onboarding-checklist
- Related runbooks: KB-011 (battery replacement triggers), KB-013 (dock/monitor failure isolation), KB-016 (lost/stolen device replacement), KB-018 (day-one kit).
