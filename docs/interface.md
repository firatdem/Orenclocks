# Orenclocks interface guide

## Start with the work

The first screen after sign-in answers three questions. Am I clocked in? Which job and phase am I on? What can I do next? Status, assignment and actions share a single area. History follows on a phone. Crew, reports and setup are visible only to the roles that use them.

## Visual language

- Use warm paper, dark ink and straight rules. A rule separates jobs, sections or actions. Avoid decorative panels around every field.
- Use League Spartan for names, page headings and readable form labels. IBM Plex Mono distinguishes navigation, time summaries and small labels. Serve both fonts locally. The [font notices](../orenclocks/static/fonts/README.md) accompany the unmodified Latin subsets.
- Use blue for active work and primary clock actions. Yellow carries the dial. A red hand marks seconds. Text always identifies the current state, including a visible error or a voided entry.
- Use a working clock as the illustration. Before sign-in it follows the device. After sign-in it uses the server clock and the organization's time zone. Punches always use database time. Reduced motion hides the second hand.

## Interaction rules

Keep the main actions at least 44 CSS pixels tall. Use visible keyboard focus, native inputs, explicit action labels and a single primary submit button per task. A phase change requires the worker to select a different assignment. A void requires confirmation and an explanation.

The crew board displays its snapshot time. Refreshing is deliberate. On narrow screens, report rows stack job and phase above labeled values so the hours remain visible without horizontal scrolling. Export uses the last period that actually ran.

Show uncertainty honestly. When a reply goes missing, keep the request available and explain that a first arrival would execute now. The user may retry or discard the local copy. A replay always refreshes current status.

## Review checklist

Before changing the interface, check a worker and an administrator at phone and desktop widths. Check a long name, an empty list, an archived assignment, a lost reply, keyboard navigation and reduced motion. Check the clock title, job name, phase and action labels together. A screenshot should make it clear what work is being recorded.
