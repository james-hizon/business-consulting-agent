# Custom Solutions Catalog — Internal Reference

**Status:** Internal catalog for Forward Deployed RevSharrk hires. Not customer-facing, not yet wired into
any retrieval pipeline. Starts as a plain document — only worth turning into a searchable index (mirroring
`framework_retriever.py`'s BM25 approach) once entries get too numerous to scan by eye.

## Purpose

Every bespoke solution built for one client (a custom metric, a custom tracked-item breakdown, or a whole
new sidebar component) that could plausibly fit another client gets logged here. The point: the second med
spa that wants a "Botox club renewal rate" tracker should be a lookup, not a rebuild.

## Workflow

1. **Before building anything custom for a client, search this file first.** Cmd+F for their vertical/subtype
   or the kind of metric they're describing.
2. **If nothing matches, build it** — using `custom_metrics` (ratio of two profile fields), `tracked_item_groups`
   (per-item revenue breakdown), or a new sidebar component (see `ConsultBChat.tsx`'s sidebar panel blocks for
   the pattern) as appropriate.
3. **If it's genuinely reusable — not a one-off tied to one client's weird edge case — add it below.**
   Skip logging anything so client-specific it'll never come up again; this catalog is for patterns, not
   a client activity log.

## Entry format

Each entry needs enough detail that someone else can apply it to a new client without re-deriving it:

| Field | Meaning |
|---|---|
| Name | Short, descriptive — this is what you'll search for later |
| Type | `metric_ratio` \| `tracked_item_group` \| `sidebar_component` \| `other` |
| Vertical / subtype fit | Which of the four verticals (and subtypes) this fits — or "universal" |
| Problem it solves | One sentence: what client need triggered building this |
| Parameters | What has to be filled in per-client to apply it (field keys, labels, thresholds) |
| Used for | Which clients it's been applied to so far (helps gauge real reuse, not just theoretical) |

---

## Med Spas

*(no entries yet)*

## Boutique Fitness

*(no entries yet)*

## Entertainment Venues

*(no entries yet)*

## Pet Care

*(no entries yet)*

## Universal (fits any vertical)

*(no entries yet)*

## Sidebar Components (non-metric, structural)

Bigger, whole-panel additions to the sidebar — not a data value, a piece of UI. These need actual frontend
work once (a new conditional block in `ConsultBChat.tsx`'s sidebar, following the existing pattern of
`mounted && <condition> && (<panel/>)`), then get toggled on per client via an `enabled_components` list on
their profile. Log the component here once built so it's reusable, not rebuilt.

*(no entries yet)*

---

## Open question

At what point does this stop being a flat doc and become a `custom_solution_retriever.py` (same `BM25Index`
class `framework_retriever.py` already uses, pointed at this file instead)? Rule of thumb from
`frameworks.md`'s own history: once there are enough entries that scanning by eye is slower than a search
box — probably somewhere around 15-20+ entries. Not before.
