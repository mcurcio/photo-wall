# Console design language

**Status:** proposed, 2026-10-09. What is built says so where it stands ("built in …"); everything else is the target. This is the one home for the console's UI rules: principles, page templates, the pattern catalogue, the save models and which concept uses which, status words and their order, and the words the console uses. It builds on [decision 0018](decisions/0018-console-by-domain-and-design-system.md) (layers, tokens, severity scale, rules S1 to S3, the look) and never contradicts it. **What** each page holds is the [operator console design](operator-console-design.md); **when** it is built is the [roadmap](roadmap.md). The procedure that applies this document to one feature is the project skill `.claude/skills/console-ux/SKILL.md`.

The owner, 2026-10-09 (chat): "This roadmap needs to be matched with a clear design language package, and a design skill that knows how to translate these individual feature concepts into a normalized UX". Earlier the same day: "i continue to be frustrated with how poorly designed the UI is." and "I would encourage focusing on a design language and building a catalog of react primitives rather than hard coding specific pages" ([0018](decisions/0018-console-by-domain-and-design-system.md#the-owners-words)).

Everything below except those quotes is a design choice.

**Contents:** [1 Principles](#1-principles) · [2 Foundations](#2-foundations) · [3 Page templates](#3-page-templates) · [4 Component and pattern catalogue](#4-component-and-pattern-catalogue) · [5 Interaction rules](#5-interaction-rules) · [6 Status and severity](#6-status-and-severity) · [7 Content and voice](#7-content-and-voice) · [8 Concept → UX translation](#8-concept--ux-translation) · [9 Enforcement](#9-enforcement)

## 1. Principles

Each principle has a test; a design or a page that fails the test is wrong, whatever it looks like. How strong each test is (compile, lint, test or review) is [§9](#9-enforcement).

| # | Principle | Test | Prior art |
|---|---|---|---|
| P1 | **One home per setting.** Every setting and every fact is changed in exactly one place; anywhere else it appears as a read-only line that links to its home. | The [settings catalogue](operator-console-design.md#11-settings-catalogue) names one "Lives on" per setting; no page renders a control for a setting whose home is elsewhere (it renders `LinkToOwner`). | 0018's H1; Home Assistant device pages link to an entity's one settings dialog |
| P2 | **Show where a setting acts.** A control that changes equipment says what it belongs to (this Frame, this display) and where it takes effect (on the display, on the Node, or in the picture Photo Wall sends). Where a page holds both groups of picture settings, the section says it: **Display (hardware)** and **Photo Wall (software)** ([0022](decisions/0022-picture-hardware-and-software-apart.md)). | `SettingRow`'s equipment variant requires `belongsTo` and `actsOn` ([§4](#settingrow)); the Picture tab's two sections each hold one group. | macOS Displays and TV menus name the device; Polaris "explain the consequence" |
| P3 | **Live on the device, then Done or Revert.** A change to a display shows on the real display while you make it; **Done** keeps it and is offered only once the Node acknowledges it presents the latest change. | `LivePreviewEditor` derives Done from the acknowledgement of the latest revision ([§4](#liveprevieweditor)). | Apple HIG Display settings; [U9](requirements.md#failure-visibility-and-recovery) |
| P4 | **Say what is true; never claim pixels.** Every status names its source and time; what nobody reported is **Can't tell since …**, never a guess. The console says what the Node reports it presents, never what the display lights up. A request is never shown as done before its device acknowledges it. | Every status carries a time; "on screen" is a [forbidden word](#forbidden-words); device actions use `AckBadge`. | [U6](requirements.md#failure-visibility-and-recovery); Home Assistant's "Unavailable" state |
| P5 | **Plain words.** Labels come from the glossary; internal words appear only under **Details**. | The [forbidden words](#forbidden-words) check. | GOV.UK content design: "use plain English" |
| P6 | **One status vocabulary, one colour meaning.** Six status words drawn on 0018's severity scale; colour means status and nothing else; the accent colour means "you can act here". | The status words are a typed domain value ([§6](#6-status-and-severity)); S3; accent classes only in an allow list of primitives. | Atlassian lozenges (one colour per meaning); Polaris tone |
| P7 | **Every page is a template.** A page's root is one template component from [§3](#3-page-templates), filled with catalogue patterns; a feature that fits no template is a design question raised before code, not a new layout. | A page's default export renders one `patterns/templates/*` component; each template takes a `LoadState` and has a story per state. | GOV.UK patterns ("use a pattern before designing your own"); Polaris page templates |

## 2. Foundations

The values live in [`tokens.css`](../central/console/src/design/tokens.css) and its TypeScript vocabulary [`tokens.ts`](../central/console/src/design/tokens.ts) and nowhere else (0018, S3). The design layer knows no Photo Wall concept. This section names the roles; it never copies a value.

| Foundation | Today (tokens.css) | Rule | Gap to close |
|---|---|---|---|
| **Colour roles** | Surfaces (`surface`, `-raised`, `-sunken`, `-input`); text (`text`, `label`, `muted`); lines (`line`, `line-input`); `accent`, `accent-tint`, `on-accent`, `focus`; severity (`ok`, `todo`, `notice`, `alarm`, `unknown`, `on-alarm`); truth kinds; `shadow` | Page = `surface`; a card or tile = `surface-raised`; a well (preview, log) = `surface-sunken`. Severity colours only through `StatusChip`, `HealthBadge` and the helpers in `ui/severity.tsx`; `todo` is orchid, its own hue, so unfinished setup never reads as the accent's blue (owner, 2026-10-11: "Recolour it"). Accent only for actions, links, selection and focus, and only inside the primitives that draw them. | A `Link` primitive, so patterns stop writing `text-accent` ([§9](#9-enforcement)) |
| **Type scale** | Console Sans (Immich's Google Sans); sizes are Tailwind's defaults, used 25 times across `ui` and `patterns` | Five roles: page title, section title, body, label, meta (receipts, units). Pages never choose a size (S2 already forbids `className` there). | Role tokens; the cost and the alternative are in [§9](#9-enforcement) |
| **Spacing and density** | `--spacing: 4px` (Tailwind step); `--spacing-row: 8px` | One density. Touch targets at least 44 px on phone (WCAG 2.5.5, Apple HIG); table rows keep `spacing-row` on desktop. A density toggle stays deferred (0018). | none |
| **Radius** | `button`, `input`, `card`, `pill` | Chips are `pill`; tiles and cards are `card`. | none |
| **Motion** | none | 150 ms ease-out for state changes (sheet in, toast in, tab change); no motion carries meaning alone; `prefers-reduced-motion` turns it off. Live previews never animate (the display is the preview). | `--duration-fast` and `--ease-standard` tokens |
| **Icons** | `ui/icon.tsx` (built in 3b-i): one `Icon` primitive, each drawing our own inline path by name (`IconName`: home, play, calendar, more, menu, check, cross), in the text's colour | An icon is either named in words (`label`) or `decorative` beside the words that already say it; the type takes exactly one. Icons appear only where words alone do not fit (the bottom tabs); everywhere else actions are words. A new icon is a new entry in `ui/icon.tsx`, never a path typed elsewhere. The recommendation recorded here before the build, Material Design Icons (`@mdi/js`), was not taken: seven drawings did not earn a dependency. | none |
| **Dark and light** | Dark first; light overrides the same tokens; follows the system unless `data-scheme` is set | Every member works in both; the catalogue walker screenshots and runs axe in both schemes for every story. | none |
| **Breakpoints** | `--breakpoint-md` (48rem, 768 px) in `tokens.css`, which `md:` and `max-md:` read; `tokens.ts` names the same width for script (`PHONE_BELOW_PX`, `PHONE_QUERY`, `WIDE_QUERY`; `ui/use-phone.ts` asks it). `--spacing-tabs` is the height of the phone's bottom tabs where they are drawn, else 0 | One switch: below `md` (768 px) is **phone**: bottom tabs, tables become cards, sheets come from the bottom, a `Menu` opens as a sheet, editors stack preview above controls. No other breakpoint changes structure. A page's own sticky bar (`SaveBar`, a live editor's bar, a flow's footer) sits `--spacing-tabs` above the bottom. | none: the switch is a token since 3b-i (the shell and the flow footer switched at 850 px before) |

## 3. Page templates

The normalized page shapes. Each is a catalogue component in `central/console/src/patterns/templates/`, so a page's shape and its states are checkable (P7). Navigation (the rail, the phone tabs, which section a page sits in) is the [operator console design §4](operator-console-design.md#4-navigation). Two recurring shapes that live **inside** a page are patterns, not templates: the [live device editor](#liveprevieweditor) (a tab of an Object page) and the [quick-action sheet](#quickactionsheet) (opened from anywhere).

**The template contract.** Every template takes its data as one `LoadState` and renders every branch, so no page can skip a state:

```ts
type LoadState<T> =
  | { kind: "loading" }                                     // skeletons in the layout's shape, never a spinner over a blank page
  | { kind: "empty"; empty: EmptyStateProps }                // the one next step
  | { kind: "error"; problem: ProblemCardProps }             // Central could not answer, with Retry
  | { kind: "ready"; data: T }
  | { kind: "stale"; data: T; since: string };               // Can't tell: last values kept, greyed, "Can't tell since 21:04"
```

Each template's stories include `Loading`, `Empty`, `Error`, `Ready`, `CantTell` and `Phone`.

### Choosing a template

| The concept is mainly… | Template |
|---|---|
| "Is it OK and what is on the wall right now?" | [T1 Home](#t1-home) |
| Many things of one kind, to find one or act on several | [T2 Object list](#t2-object-list) |
| One thing the user manages (a Frame, a Node), including adjusting its display | [T3 Object page](#t3-object-page) (with `LivePreviewEditor` in a tab) |
| Authoring content with many fields and a preview (Scene, Photo source) | [T4 Editor](#t4-editor) |
| Something over time: blocks, lanes, holds, "why now" | [T5 Timeline](#t5-timeline) |
| Where things hang: arranging Frames to scale on a Wall | [T6 Layout canvas](#t6-layout-canvas) |
| First-run steps that each turn green from a real check | [T7 Setup checklist](#t7-setup-checklist) |
| House-wide configuration of one area (Photo library, Integrations, Backups) | [T8 Settings area](#t8-settings-area) |
| A short, frequent action from anywhere | not a page: [`QuickActionSheet`](#quickactionsheet) |

**Listed exceptions** (no template, and why): **Sign-in** is a standalone form outside the app shell (nothing else can render before it; GOV.UK sign-in pattern). **Phone layout** (F6) is a property of `AppShell` and every template, not a page.

### T1 Home

- **Anatomy:** house word + one sentence; `ProblemCard`s pinned on top (worst first); `OverrideBanner`s for holds and takeovers; a `StepProgress` per request in progress; quick actions (Show now, All off/on); the `WallMap` per Wall, with its now/next strip. As built in 3b-i it is `HomeBoard` on the Home page ([§4](#members-for-home-3b-i-slice-2)).
- **Use** for the console's landing only. **Not** for setup tasks (T7) or settings.
- **States:** Empty = no Frame yet → the one next step (as built: "Add your first Frame on the Wall"; the Setup checklist's next step once T7 exists, delivery 6). Error = Central did not answer → one Can't tell card for the house, never "All good". Stale = a read failed after one answered → the last document, each tile sunk and dashed with "Can't tell since …" (never faded: fainter text fails contrast). Can't tell = per tile.
- **Phone:** one column; tiles two across; Show now in the bottom tabs, All off and All on above the walls ([design §4](operator-console-design.md#4-navigation)).
- **Prior art:** Home Assistant dashboard tiles; Atlassian Statuspage header.

### T2 Object list

- **Anatomy:** `EntityHeader` (title, add action); `EntityList` grouped, worst first; bulk actions on selection; each row opens its T3 page.
- **Use** for Frames, Nodes (Hardware, where Central states itself above them in a `LayerStatus`), New Nodes waiting, Scenes, Photo sources, Groups, the Never show list (rows as a `MediaGrid`). **Not** when there is only ever one of the thing.
- **Phone:** each row becomes a card: name, status chip, one secondary fact; no sideways scrolling.
- **Prior art:** Polaris IndexTable (cards on small screens); GOV.UK summary list.

### T3 Object page

- **Anatomy:** `EntityHeader` (name, where it sits, status, live view where one exists, two or three header actions) then `Tabs` **only when the object has more than one concern**; a Node's page has none, so it is one column of `Section`s with no tabs (tabs would hide its danger zone and its actions on a phone). The header's title is the page's one top heading: the template's shell takes `ownsHeading={false}` and renders no section heading of its own, and `EntityHeader` takes `level` so the title is an `h1` here and an `h2` where a header sits inside another page; **one tab = one concern** (the Frame page's tabs are [design §5](operator-console-design.md#5-the-frame-page)). With tabs, the first is Overview (read-only). Each tab or section has its own `LoadState`. Irreversible actions sit in a danger zone (a `Section` titled "Danger zone", with no tone of its own) at the bottom of the last tab or section.
- **Use** for anything the user manages as a thing. **Not** for authoring content (T4).
- **States:** besides the contract, an unbound Frame shows every tab with the binding picker where equipment is needed (design §5); no offline rule: a page does not judge whether a Node can be reached (that would be a second judge beside Central's), so controls that need the Node stay enabled and Central's refusal of a request is worded where it was pressed.
- **Phone:** tabs scroll as a strip; header collapses to name + status; the one or two everyday actions stay buttons on one line (`ActionRow`); the rest, Rename included, are in More at its end, so the page's own content starts on the first screen.
- **Prior art:** Home Assistant device page (controls, sensors, configuration, diagnostics); signage "screen settings" pages.

### T4 Editor

- **Anatomy:** `EntityHeader` (name, kind); `Section`s of `SettingRow`s in a fixed order of concern; a live preview (`MediaGrid` with count, or a preview on a chosen Frame) beside it; a `SaveBar`.
- **Use** for Scenes and Photo sources. **Not** for equipment (T3) or single toggles.
- **States:** the preview has its own `LoadState`; its Empty is "No photos match", naming the filter that removed most.
- **Phone:** preview collapses to a count bar that opens the grid; sections become disclosures.
- **Prior art:** Polaris contextual save bar; Immich's search filters.

### T5 Timeline

- **Anatomy:** a time axis with a now line; `TimelineLane`s (the Power lane on top, then content lanes); a block opens its editor in a `Sheet`; `OverrideBanner` for holds; "Why is this playing?" opens an explanation sheet.
- **Use** for the Schedule page. A Frame's day on its Overview tab is a single `TimelineLane` inside T3, not a second Timeline page.
- **States:** Empty = only the Default Scene band, with "Add a Schedule"; Can't tell = lanes hatched after the last report.
- **Phone:** one day at a time, vertical axis, swipe between days.
- **Prior art:** Google Calendar week view; thermostat schedules with hold and resume (ecobee, Nest).

### T6 Layout canvas

- **Anatomy:** a Wall tab per wall plus "+ Wall"; a canvas drawn to real scale in house units; `WallTile`s dragged and resized, with keyboard nudge; overlaps flagged; a side panel for the selected Frame's placement fields.
- **Use** for Frames › wall layout (C1). **Not** for Home's live map (T1 uses `WallMap` read-only).
- **States:** Empty = "Add your first Frame"; Can't tell does not apply (placement is Central's own data).
- **Phone:** view and select only; placement edits through the side panel's fields, not drag.
- **Prior art:** macOS Displays arrangement; Home Assistant floor plans.

### T7 Setup checklist

- **Anatomy:** a `Checklist` of steps: title, one-line why, status from a real check (never a click), the action that fixes it; the next step expanded.
- **Use** for first-run setup. **Not** for ongoing health (T1).
- **States:** each step Not started, Checking, Done (with when), Problem (`ProblemCard` inline, `todo` severity); the page hides itself when done (design §9).
- **Phone:** one step open at a time.
- **Prior art:** GOV.UK task list; Polaris setup guide.

### T8 Settings area

- **Anatomy:** title; `Section`s of `SettingRow`s; a connection area has a live check list ("Broker connected → Home Assistant online → 12 devices published") and a **Test** button with a counted result; a danger zone last.
- **Use** for every Settings › area. **Not** for settings of one Frame or one Scene (they live on that object).
- **States:** Empty = not set up (an `EmptyState` naming what it gives you); Testing; Connected (with counts); Problem (the error template).
- **Phone:** one column, rows full width.
- **Prior art:** Immich's administration settings; Home Assistant integration entries; Polaris annotated sections.

## 4. Component and pattern catalogue

Layers and import rules are 0018's. A **primitive** (`src/ui`) knows no Photo Wall concept; a **pattern** (`src/patterns`, templates in `src/patterns/templates`) takes plain data and links; a **domain component** (`src/domain`) turns one domain's model into pattern props. New primitives come from shadcn on Base UI where one exists. Every member has a story file; the catalogue walker renders each story in dark and light, runs axe and diffs a baseline.

Members load-bearing in deliveries 1a to 1c have a props sketch below; every other member is named with its purpose and the delivery that introduces it, and its props are written when that delivery starts.

### Existing members

| Member | Layer | Keep / change |
|---|---|---|
| `Button` | ui | Keep. Every Button is a 44 px target below `md` (no `size` prop). One `primary` per view; `danger` only in danger zones and `ConfirmDangerous`. |
| `Dialog` | ui | Keep (its in-flight rule stands). Base of the dialog guards. As built: `finalFocus` (where focus goes when it closes, for an opener its own write can remove; default: what opened it), and the popup is bounded to the viewport, its body scrolling, so its confirm and Close stay reachable on a phone with the keyboard open. |
| `Disclosure` | ui | Keep: the one way to show **Details ›**. |
| `Section` | ui | Keep (an error boundary whose fallback stays a plain primitive message; a page that needs the error template wraps content in `ProblemCard`). A danger zone is a `Section` titled "Danger zone" (no `tone`). A `plain` one is a part of its page and is headed as a list is. `beside` is its state, right after the title; `action` is what stops or changes the whole section, at the end of the title's line whatever the title: not a `Split`, whose action drops to a row of its own under a long one. |
| `StatusChip` | ui | Keep: the **one chip** for status. |
| `Table` | ui | Keep, desktop only; `EntityList` switches to cards below `md`. |
| `severity` helpers | ui | Keep; importable only by ui and patterns (S2 already). |
| `EntityHeader` | patterns | Keep. As built: `level: 1 \| 2` (the title's heading level; T3 passes 1), `status` (a `Verdict`), `since` ("since 21:04", beside the chip) and `way` (the one way on, after it: the Frame's page passes `FindTheCause`), `actions` (wrapping). A title is changed in a `SaveDialog` from the header's More menu, never typed in place, so a phone's header stays one line. Still planned: a `live` slot; its links move to the `Link` primitive (accent rule). |
| `EntityList` | patterns | Keep. Cards below `md`, a loading state (built). Change: selection and bulk actions. |
| `EntityPage` | patterns | Becomes `templates/object-page` (T3) with `tabs`; `EmptyState` moves to its own pattern. |
| `FactRow`, `FactGroup`, `Note` | patterns | Keep, **for Details only**: truth kinds are evidence, not everyday labels. |
| `LayerStatus` | patterns | One part that states itself: what it is, its state in chips, since when, why, its one fix, Details ([members for a Node](#members-for-hardware-and-a-nodes-page)). Not `ProblemCard`, which exists only when something is wrong and always offers a button. |
| `HealthBadge` | patterns | Keep: renders any `Verdict`. Live Frame health reaches it as the domain's branded verdict ([§6](#6-status-and-severity)). |
| `LinkToOwner`, `OwnerLinks` | patterns | Keep: the read-only line for P1 ("Now on · next off 23:00, set by Schedule › Power lane"). |

### Primitives for deliveries 1a–1c (`src/ui`)

```ts
// Tabs — one tab per concern; Base UI Tabs' controlled API. The caller keeps the value (in the address);
// only the selected panel is mounted. Where the tabs do not all fit, they scroll sideways: the end fades, and the
// selected tab is brought into view.
interface TabsProps { label: string; tabs: readonly { value: string; label: string }[]; value: string; onValueChange(value: string): void; children: React.ReactNode }

// Inline and Stack — layout primitives so patterns and domain components never write flex classes.
// Inline: controls side by side, wrapping on a narrow screen. Stack: blocks one under the other, evenly spaced.
// With a label, either becomes a named group.
interface InlineProps { label?: string; children: React.ReactNode }
interface StackProps { label?: string; children: React.ReactNode }

// ActionRow — an object's everyday actions on one line: on a phone they share the line's width; the rest is behind
// `more` (a Menu), last.
interface ActionRowProps { more?: React.ReactNode; children?: React.ReactNode }

// Split — content and its trailing action on one line ("Show ›", a "More" menu, a checkbox, Close, Undo): the
// action never shrinks and never breaks inside a word, even under a container that wraps text anywhere; when the line
// is too narrow for both, the action moves to a row of its own, at the end. Every strip and card header with an action
// is a Split (EditorPage's and FitBoard's lines, MediaCard's header, Sheet's title, UndoToast).
interface SplitProps { children: React.ReactNode; action: React.ReactNode; as?: "div" | "span"; align?: "center" | "start" }

// Field — owns label, help and error wiring for one control (aria-describedby). `notes` are short facts on one
// line under the help (a setting's default, where it acts) that also describe the control. Its context gives the
// control its id, its describedby and the label's id (`labelId`), so a control that is a group is named by the label.
interface FieldProps { label: string; help?: string; error?: string; notes?: readonly string[]; children: React.ReactElement }

// Slider — shows its value and unit as text (or `format`'s words, e.g. a display's level "46 % (117 of 255)"); commits on release, previews on drag; follows the pointer while held whatever the caller does with a preview.
interface SliderProps { value: number; min: number; max: number; step: number; unit: string; format?(v: number): string; onPreview?(v: number): void; onCommit(v: number): void; disabled?: boolean }

// SegmentedControl — 2 to 5 exclusive choices (nudge step, a choice of a few). Alone it shows and carries its `label`;
// inside a Field the Field's label names the group (aria-labelledby) and its help describes it, and `label` is unused.
// `layout: "grid"` lays four longer choices two by two on a phone (How the screen hangs) instead of a ragged second row.
interface SegmentedControlProps<V extends string> { label: string; value: V; options: readonly { value: V; label: string }[]; onChange(v: V): void; layout?: "row" | "grid" }

// Switch — an on/off setting that applies at once.
interface SwitchProps { checked: boolean; onChange(checked: boolean): void; disabled?: boolean }

// Sheet — bottom sheet below md, side sheet above; focus trapped; Escape closes unless busy.
interface SheetProps { open: boolean; onOpenChange(open: boolean): void; title: string; busy?: boolean; children: React.ReactNode }

// Toast — transient, one action, role="status", never takes focus; pauses while hovered or focused.
interface ToastProps { message: string; action?: { label: string; onAction(): void }; seconds: number }

// Select — one choice from a list too long for SegmentedControl (the waiting Node in Replace with…). Field owns its label.
interface SelectProps<V extends string> { value: V | null; options: readonly { value: V; label: string; hint?: string }[]; onChange(v: V): void; placeholder?: string; disabled?: boolean }

// NumberInput — a number with its unit, for a Position's pixels and Scene settings in days or percent. Field owns its
// label and error; arrow keys step by `step`, and the value commits on blur or Enter.
interface NumberInputProps { value: number | null; unit: string; min?: number; max?: number; step?: number; onCommit(v: number): void; disabled?: boolean }

// Tag — a neutral small label ("On the display", "Photo Wall (software)"); never a severity colour.
interface TagProps { children: string }
```

Later primitives: `Link` (accent text; 1a, with the accent rule), `Input` (not needed for sign-in after all), `Combobox` (4). Built since: `Menu` (delivery 4; link entries and the phone's sheet in 3b-i), `Skeleton` and `Icon` (3b-i, [below](#members-for-home-3b-i-slice-2)).

### Patterns for deliveries 1a–1c (`src/patterns`)

#### SettingRow

The one anatomy for a setting; one discriminated union so an equipment setting cannot omit where it acts (P2). Prior art: Polaris SettingToggle; iOS Settings rows.

```ts
type ActsOn = "display-hardware" | "node";   // "On the display" · "On the Node"; picture settings are grouped by section instead (0022)
type SettingRowProps = SettingRowBase & (
  | { kind: "equipment"; belongsTo: "frame" | "display"; actsOn: ActsOn }
  | { kind: "content"; inherited?: { from: OwnerLink; onOverride(): void } }   // Scene / Photo source / Frame override
  | { kind: "house" }
);
interface SettingRowBase {
  label: string;
  help?: string;                  // one plain sentence
  control: React.ReactElement;    // an unlabelled ui control: the row's Field labels it, and help, actsOn and
                                  // defaultLabel are the Field's help and notes
  defaultLabel?: string;          // "Default: 1.5 s"
  onReset?(): void;               // shown only when the value differs from the default
  state: "idle" | "saving" | "saved" | "error";
  error?: string;
}
```

Stories: `EquipmentOnDisplay`, `EquipmentPictureAdjustment`, `ChangedFromDefault`, `Inherited`, `Overridden`, `Saving`, `Error`, `Disabled`. A11y: the label names the control; help and `actsOn` join `aria-describedby`; Reset says what it resets to.

#### EmptyState

```ts
interface EmptyStateProps { title: string; body: string; action?: React.ReactNode }
```

Says what will be here and the one next step. Prior art: Polaris EmptyState. Stories: `WithAction`, `NoAction`.

#### ProblemCard

The [error template](#the-error-template) as a type. Prior art: GOV.UK error summary; Atlassian section message.

```ts
type ProblemAction = { label: string; onAction(): void } | { label: string; href: string };
type ProblemCardProps = ProblemBase & (
  | { scope: "live"; subject: string; since: string; action: ProblemAction }   // a Frame or Node problem; since = Central's receive time
  | { scope: "central"; action: ProblemAction }                                // template-wide: "Central did not answer"
  | { scope: "setup"; subject?: string; action: ProblemAction }                // an unfinished setup step: no "since"
  | { scope: "action"; subject?: string; action?: ProblemAction }              // a request just made was refused ("The Node refused the new position")
);
interface ProblemBase {
  verdict: Verdict;           // severity + plain words; a live Frame problem passes the domain's status verdict
  what: string;               // plain cause naming the failing part
  doing: string | null;       // "Photo Wall retried 3 times."; null when nothing is automatic
  details?: React.ReactNode;  // FactRows inside Disclosure
  variant?: "card" | "inline" | "banner";   // banner = house-wide (Central or network down)
}
```

A value refused where it is typed (out of range, a duplicate name) is not a `ProblemCard`: it is the control's `Field` `error`, next to the value. A refused request (`scope: "action"`) needs no button of its own when trying the same control again is the fix; every other scope must offer one.

Stories: `NotShowing`, `NeedsALook`, `CantTell`, `SetupTodo`, `CentralUnreachable`, `RefusedAction`, `Inline`, `HouseBanner`, `WithDetails`. A11y: `role="alert"` only for a problem that arrives while the page is open; otherwise a region with a heading.

#### AckBadge

Whether the Node has acknowledged a requested change. Two states only; a missing acknowledgement past the action's deadline is a `ProblemCard` inline, not a badge state. Prior art: "Saving… / Saved" indicators; [U9](requirements.md#failure-visibility-and-recovery).

```ts
type AckBadgeProps =
  | { state: "requested" }                      // "Sent, waiting for the Frame"
  | { state: "acknowledged"; at: string; note?: string };   // "Presented · 21:04:07"
                                                // note: "Presented · 18:30:41 (your last change was refused)"
```

`at` is Central's `presented_at` for that revision, written HH:MM:SS by the console's one time formatter (`timeWords.js`) in the browser's time zone; when the House timezone arrives (2b) the same formatter switches to it ([units and times](#units-times-and-numbers)).

Stories: `Requested`, `RequestedAction`, `Acknowledged`, `AcknowledgedRefused`, `AcknowledgedNoTime`. A11y: `role="status"`, polite; announces only the change to acknowledged.

#### LivePreviewEditor

The live device editor: a tab of T3 for anything that changes what a physical display shows (Position, Picture).

```ts
interface LivePreviewEditorProps {
  label: string;                 // the region's name ("Position of Living room left")
  latestRevision: number;
  ack: { revision: number; at: string } | null;   // the newest revision the Node acknowledged presenting
  dirty: boolean;
  onDone(): void;
  onRevert(): void;
  controls: React.ReactNode;     // BoxEditor + NudgePad (Position), or picture sliders
  mirror?: React.ReactNode;      // a scaled outline of the output
  busy?: boolean;                // a Done or Revert is in flight
  status?: string;               // the words shown while no preview session runs ("Not previewing. Move the picture to start.")
  problem?: ProblemCardProps;    // inline, e.g. no acknowledgement by the deadline; scrolled into view above the bar on a phone
  problemLine?: string;          // the problem's one sentence, also in the bar on a phone (where the bar may cover the card)
  lastRefused?: boolean;         // the last change was refused: the AckBadge says "(your last change was refused)"
  doneBlocked?: string;          // Done cannot keep the draft (Central refused it): not offered, these words say why
  notes?: readonly React.ReactNode[];   // one-line notes, e.g. changes reverted after the editor was left
  unavailable?: { reason: string; action?: React.ReactNode };   // unbound (with the binding picker), or Node offline
}
```

- **Done** is enabled only when `ack?.revision === latestRevision` (P3); pages cannot pass an enabled flag.
- **Leaving with changes** opens the `LeaveGuard` dialog (Keep or Revert).
- **The tab is hidden** (another tab, phone locked): the draft stays in the page and resumes when the tab is shown again; nothing is reverted.
- **The page is left or closed:** the console stops holding the preview session, Central lets it expire and the Node returns to the last kept values ([U9](requirements.md#failure-visibility-and-recovery): the diagnostic "expires or is disabled"). The next visit shows a note: "Your unsaved changes were reverted at 21:10 because the editor was closed."
- **The bottom bar** (AckBadge, Done, Revert) is sticky to the bottom of the screen only below `md`; above it, it sits under the controls.
- Stories: `Clean`, `NoSession`, `Requested`, `Acknowledged`, `Busy`, `NoAckProblem`, `Unbound`, `PiOffline`, `RevertedNote`, `Phone`. A11y: Done's disabled reason is visible text; the nudge pad has arrow-key bindings and labelled buttons.

Prior art: Apple HIG display arrangement; projector keystone menus.

#### BoxEditor and NudgePad

The Position controls, as patterns (they know a screen and a box, not Frames). Since [0030](decisions/0030-frame-box.md) a Frame's Position is one upright box on the screen as it hangs, its width and height set independently (owner, 2026-10-19: "I need to be able to set width and height independently, along with the position of that box on the display"); the box is the Frame's shape, so nothing locks an aspect. Before it the Position was a rectangle of the Frame profile's shape ([0029](decisions/0029-render-planes.md)), and before that four corners. Prior art: macOS Displays arrangement; a crop box with free edges.

```ts
// BoxEditor (patterns/box-editor.tsx): the screen drawn to its shape as it hangs, the Frame's box on it.
// Drag the box to move it, any of its four edges or four corners to resize it (the opposite edges stay
// put). It holds no geometry rule: every move and size is the caller's to accept (domain/position-box.ts).
interface PixelRectangle { x: number; y: number; width: number; height: number }
type ScreenEdge = "top" | "right" | "bottom" | "left";
type BoxHandle = ScreenEdge | "top-left" | "top-right" | "bottom-right" | "bottom-left";
interface BoxEditorProps {
  label: string;
  screen: { width: number; height: number };   // the screen as it hangs, in pixels
  picture: PixelRectangle;                     // the box on it (src/placement.js `placeBox`): it always lies on the screen
  pictureLabel?: string;                       // its name, drawn in it when there is room (default "Picture")
  topEdge?: ScreenEdge;                        // the display's own top edge, drawn thicker (a turned screen shows its turn)
  onMove(dx: number, dy: number): void;        // proposed move in whole screen pixels
  onResize(handle: BoxHandle, dx: number, dy: number): void;   // an edge reports only its own axis
  onArrow(dx: number, dy: number): void;       // arrow keys on the focused drawing: -1, 0 or 1 per axis
  disabled?: boolean;
  aside?: React.ReactNode;                     // the controls: beside a portrait screen on a wide page, below otherwise
  help?: React.ReactNode;                      // how to use it: above the drawing; on a phone folded under it
  helpSummary?: string;                        // the phone's fold ("How to move and size it")
}
// NudgePad — four labelled arrow buttons; each press is one step, the caller decides its size (1, 10 or 50 px)
// and what a step does; `words` renames the buttons ("Wider", "Taller") when they size rather than move.
interface NudgePadProps { label: string; subject: string; words?: Partial<Record<"up" | "left" | "right" | "down", string>>;
  onNudge(dx: number, dy: number): void; disabled?: boolean }
```

Stories: `BoxEditor/Default`, `/Turned`, `/Small`, `/WholeScreen`, `/Disabled`; `NudgePad/Default`, `/Disabled`. A11y: the drawing is focusable and named; Tab then reaches each handle, edges before corners, and the arrow keys report that handle's resize (an edge's on its own axis only), while on the drawing they move the box, as the NudgePad does, whose buttons name their direction and subject ("Move up: the picture"); Left, Top, Width and Height have number fields. The handles are drawn in the accent (a square at each corner, a short bar at each edge's middle) and each takes the pointer over 44 CSS pixels however small the drawing is shown (§2), reaching into the box at most a quarter of its width or height, so a press in its middle always moves it; a box too small for three handles across or down keeps only its corners. The drawing keeps its shape within its own size and, on a phone, 45 % of the viewport's height (`--spacing-drawing-phone`), so a portrait screen gets narrower, never taller, and the sticky bar never covers it.

**How the screen hangs** (`domain/frame-turn.tsx`, on the Hardware tab) is a four-way choice in words (`domain/turn-words.ts`, their one home: Upright, Top to the right, Upside down, Top to the left), applied the moment it is chosen, with no Done (its save model is §8's row "B4 How the screen hangs"); its label asks "Which way is the top of the screen?", its help says which edge that is (the one at the top when the display stands on its feet), and on a phone the four sit two by two. Stories draw `FrameTurnChoice`: `Upright`, `TopToTheRight`, `Sending`, `Refused`.

A Position's numbers and words have one home, `domain/position-box.ts`: the screen as it hangs (`screenOf`), the box in whole pixels of it and back (`boxPixels`, `boxFromPixels`), a move and a resize that stop at the screen's edges and at 1 pixel (`movedBy`, `resizedBy`), the Frame's shape (`shapeWords`: "1,920 × 1,080 pixels, 16:9") and its physical size (`sizeWords`: centimetres and the diagonal in inches); the editor, its History and the Hardware tab's Frame facts all say a Position through it. A box cannot leave its screen, so there is no refused rectangle and no "nearest position that fits".

#### Dialog guards

```ts
// LeaveGuard — leaving a live editor with unsaved changes. Plain, not dangerous: both choices are undoable.
// Keep waits for the Node's acknowledgement like Done: keepBlocked disables it, with the reason shown.
interface LeaveGuardProps { open: boolean; onKeep(): void; onRevert(): void; onStay(): void; keepBlocked?: { reason: string }; busy?: boolean }

// ConfirmDangerous — only for what cannot be undone. The button repeats verb + object ("Retire Node pw-3f2a").
interface ConfirmDangerousProps { open: boolean; title: string; consequence: string; confirmLabel: string; preview?: React.ReactNode; onConfirm(): Promise<void>; onCancel(): void }
```

Stories: `LeaveGuard/Default`, `/KeepBlocked`, `/Busy`; `ConfirmDangerous/Default`, `/WithPreview`, `/Busy`, `/Error`. Prior art: GitHub danger zone; Apple HIG destructive actions.

As built: `ConfirmDangerous` is not a member of its own. `SaveDialog` with `danger` does its job, and with `ready` (false until a handle is typed) it is a type-to-confirm (Retire Node, the `SaveDialog/Typed` story).

#### UndoToast

```ts
interface UndoToastProps { message: string; onUndo(): void }   // Toast with seconds: 10
```

Prior art: Material snackbar with action. Stories: `Default`, `Undone`.

#### QuickActionSheet

A short, frequent action from anywhere: What → Where → How long, each with a default pre-selected; one primary button naming the outcome.

```ts
interface QuickActionSheetProps {
  open: boolean; onOpenChange(open: boolean): void;
  title: string;                                            // "Show now", "Copy picture settings"
  steps: readonly { label: string; control: React.ReactNode }[];   // at most three
  primary: { label: string; onAction(): Promise<void> };    // "Show for 1 hour"
  busy?: boolean; error?: ProblemCardProps;                 // the sheet stays open on error
}
```

Use for Show now, Pause, Copy to other Frames, Replace with…. More than three steps is a T4 Editor. Stories: `ShowNow`, `CopyToFrames`, `Busy`, `Error`, `Phone`. Prior art: Material 3 bottom sheet; Apple HIG action sheets.

#### TargetPicker

Frames and Groups, every current Frame pre-selected **explicitly**, with "All Frames, including ones added later" as a separate choice ([design §12](operator-console-design.md#12-where-a-power-users-expectation-meets-a-written-requirement)).

```ts
type Target = { kind: "frames"; frames: readonly string[] } | { kind: "group"; group: string } | { kind: "all-frames" };
interface TargetPickerProps { frames: readonly { key: string; name: string; room: string }[]; groups: readonly { key: string; name: string }[]; value: Target; onChange(t: Target): void; exclude?: readonly string[] }
```

Stories: `Default`, `GroupChosen`, `AllFramesChosen`, `ExcludesThisFrame`.

### Members for delivery 4's photo pages (follow-ups D1)

| Member | Layer | Purpose | Stories |
|---|---|---|---|
| `MultiToggle` | ui | Two to seven choices (a week's days) any of which can be on together (Base UI ToggleGroup); each shows its state, not by the accent alone: "on" or "off" in words, or `stateWords` where on and off would read as display power (Night off: "✓" and nothing); `required` keeps one on | Default, AllOn, InField, Disabled |
| `Sheet` | ui | The sheet of §2: from the bottom on a phone, from the side above `md`, above the page's sticky bars | Default |
| `Menu` | ui | Overflow actions behind a "More" button named for what it acts on ("More actions for garden"). An entry is an action (`onAction`) or a link (`href`); `as` is `auto` (a list under the button, and a `Sheet` from the bottom on a phone, each entry a 44 px target), `popup` or `sheet`. `onAction` is handed the menu's own button, so a dialog it opens gives the focus back there. An entry that is not offered is absent from `items`, never disabled for that. `face`: the word More, or `dots` where the button repeats on every tile | Default, WithLinks, AsSheet |
| `EditorPage` | patterns | T4: form and preview side by side from `lg` (the preview sticky), stacked from `md`, a count line opening the preview in a `Sheet` on a phone; the `SaveBar` last | Default |
| `SaveBar` | patterns | An editor's Save and Discard, with the refusal beside them. `pending` (something to save) keeps it at the bottom of the view; with nothing to save it stands where it is written and covers nothing | Default, Refused, NothingToSave |
| `UndoToast` | patterns | As specified above; the count pauses while hovered or focused, and `onExpire` makes the action final (a Source's Delete is sent then) | Default |
| `MediaGrid` | patterns | Thumbnails in justified rows, each at its photo's own ratio (Immich's timeline), never a square crop, since a photo's shape is what a Frame judges it by; "Show more"; with `pick`, each is pressed to pick it and says so | Default, WithMore, ReadingMore, Picking |
| `FitBoard` | patterns | How a selection of photos fits the Frames, composed for its moment (follow-ups C1 and two design reviews; owner, 2026-10-11: "allow me to preview the content selections and transient Frame compatibility"; "preview is an idea, rather than a specific widget. Because what is being previewed is context dependent"). Its `lead` says what leads: `shapes` (a Source being edited: the selection's `ShapeMap` first, then the Frames it can feed), `wall` (a Scene's Photos step: its Frames side by side in a `WallStrip`, each Frame's counts and reasons under "Each Frame"), `crop` (right under a crop limit being set: the shapes each Frame takes at it, then each Frame's count), `frame` (a Frame's own page, one board per Scene: the Frame's tile and the photos it would show lead, then its counts) or `frames` (the rows, the `ShapeMap` under **Why**). A Frame nothing fits (`alarm`, "Nothing fits") or with too few photos to change (`notice`, "Few photos": fewer than two, or fewer than the Frames sharing the selection, as a photo never shows on two Frames at once) says so **once**, where the Frame is drawn (its tile on a wall, else its row), on a `StatusChip` with one plain sentence and its action; never a separate warning card. `named={false}` on a Frame's own page. Sizes `full`, `compact`, `strip` (Review, Show now: one line and the Frames side by side, small, opening the full board in a `Sheet`; the line over a strip is a neutral count, "Fits 1 of 2 Frames", or with one Frame the selection's count, as each tile says its own alert) and `line` (a `full` board is its line below `md`, a `wall` and a Frame's own page keeping a strip of small tiles); the last answer stays, dimmed under a thin line, while a newer one is read, and greyed as Can't tell when a read fails. It judges nothing: `src/domain/photo-fit.ts` is the one home of its words (every sentence, the "Judged at …" line from the host's `JudgedAt`, and the photo sheet's "Plays from" clause per Frame; each starts with a capital, a Frame's name turned inside the sentence) and its read (Central's one analysis, `POST /v1/operator/photo-fit/analysis`) | Ready, Partial, NoneFit, Reading, Loading, Empty, CantTell, Error at each size; SourceEditor, SceneWall, PlaybackCrop, ReviewStrip, FramePageRow, FramePageNoneFit |
| `WallStrip` (+ `FrameFitTile`) | patterns | A selection's Frames side by side (follow-ups review): each a `FrameFitTile` at its Frame output's shape, filled with a different photo it would show (the answer's leads are distinct, as the Planner's picks are), its name, "N of M fit", and its alert (chip, sentence and action; the chip alone when small). `FrameFitTile` is also the Scene's Frames step's tile beside each checkbox | Wall, AllFit, Small, Faded, PickerTile |
| `FrameFitRow` | patterns | One Frame of a Fit board: its tile at its output's shape filled with what it would show (`FrameTile`; left to the strip under a wall), name and ratio (left out on the Frame's own page), "N of M fit", a bar of fits and refusals in neutral patterns (never a severity colour) with its legend, its alert, at `full` photos cropped as it crops them (beside a large tile in the `pictures` layout), "Why N don't fit" with each reason's photos, the Frame output it is judged at in pixels under **Details** (a Frame whose screen size is not known is not judged: the board says so in its own line), never the Display's mode | Ready, NoneFit, FewPhotos, Unmeasured, Compact, Draft, Unnamed, UnderWall, Pictures |
| `ShapeMap` | patterns | The selection's photo ratios as bars on a log axis (9:16 and 16:9 either side of 1:1), and under them each Frame's band of ratios at the crop limit judged; the accent only on a focused Frame's band; the same figures as a table under **Details**; ratios as numbers, never orientation words | Default, OneFrameFocused, Empty |
| `CropThumb` (+ `FrameTile`) | patterns | A photo at its own ratio with the Frame's window drawn where Central put it: the kept part clear, the cut-away dimmed (Immich's crop tool look), a window the Frame would not show dashed; it opens the photo sheet | Fits, RefusedFace, RefusedShape, Video, Openable, Tiles |
| `MediaCard` (+ `MediaCardAdd`, `MediaCardList`) | patterns | T2's card for a thing made of photos: a four-photo mosaic, its name, its count, what it holds, its status chip and More; or, in a form, a choice by checkbox or radio; "+ New …" as the list's last card. `layout="row"` (in a list with `rows`): one card to a row, the photos beside the words, for a thing with several facts and actions (Playing now, Schedules, choosing a Scene); `detail` is then a line or a list of lines. `name` names the card when its title is not enough | Default, Empty, Chosen, List, Row, RowPhone |
| `ChoiceGroup` | ui | A fieldset for choices that carry their own look (Scene cards): `label`, `reason?` (the problem, under it and said with it) and `empty?` in place of the choices | Default, Refused, Empty |
| `QuestionRows` | patterns | One row for each thing with its chip, what it does now, and questions answered in place (Now: **Why?** and **Why nothing new?** for each Frame). Each answer opens under its row and stays until closed, and is drawn only while open, so a closed one reads nothing | Default, Answered, Phone, Empty |
| `RecordRows` | patterns | Records of something that happens to each thing (a Node's install, a release's download, a step of a rollout): its name (a link where it has a page), its state in words, quiet lines, its facts and its actions. A table's columns do not fit a phone; these rows do, with the actions under the words. Photos in an order have their picture at the left and their menu (`action`) at the end | Default, Photos, Phone |

### Members for Power and the week (2a, 2b)

Built in [#86](https://github.com/mcurcio/photo-wall/pull/86). Every time they show is a house-time string Central worked out ([0021](decisions/0021-power-timetable-and-repeating-schedules.md)); none works out a time or reads the browser's zone.

| Member | Layer | Purpose | States |
|---|---|---|---|
| `WeekCalendar` | patterns | Seven house days, Monday first, as lanes of bands on a time axis, a now line, Previous / Next week; every band has an accessible name and is also a text list. It takes lanes of plain bands, so Home Assistant holds (3) and several walls (6) add data, not components. Replaces the planned `TimelineLane`. Drawn at its box's own width (text never scales); its bands use the status tokens `--color-band-*`, never the accent | Default, Held, Empty, Phone |
| `PowerLane` | domain | The week page's Power lane over the content calendar: solid bands while displays should be on, grey Night off, hatched holds labelled with who set them ("Held off · console") each with **Resume schedule** (#91) | NightOff, Held, Phone |
| `UnreachedNodes` | domain | The week page, and Home once All off, All on or Resume schedule was pressed there, under what the press said: the Nodes that do not hold the Night off, house time and holds stored now, by their Frames, each with why (off or out of reach, sent it and not taken, can't tell) and a link to the Node; nothing when every Node has it. On the Picture tab, under a Copy's results, the same of the picture settings copied (`about="picture"`, [0060](decisions/0060-picture-settings-live-on-the-pi.md)) ([0059](decisions/0059-night-off-runs-on-the-pi.md)) | Default, CantTell, Picture, Phone |
| `HoldBanner` | domain | The hold in force above the week: what it holds, until when (one row per group of Frames that end together, each Frame at its own next change), and **Resume schedule** (the planned `OverrideBanner`'s `"power-hold"`) | HeldOff, HeldOnUntilResumed, HeldEachUntilItsOwnChange |
| `HoldLastsControl` | domain | **A hold lasts** (#90) beside All off and All on, folded behind the line that says what it is now: until each Frame's next change, or until I resume; saved when chosen, for holds pressed from then on | (in Pages/Week) |
| `NightOffEditor` | domain | Night off's Rules: off and on as a clock time or sunrise/sunset ± minutes (#80, #81; sun choices disabled with "Set the house location" linking to Settings › House while no location is set), days, which Frames (#82: every current Frame ticked, or "All Frames"), "Turn displays off" or "Show black" (#83); a note while Night off waits for the house's timezone (Settings › House never saved) | Default, SunAndChosenFrames, WaitsForZone |
| `FrameWhy` | domain | Why is this playing? on the Frame page's Overview (E6): the winner and what it beat ("Evenings is playing; it beat the Default Scene (lower priority)", "… admitted earlier", "… kept out by a protected Scene") and the power line ("Resting: Night off until 07:00", "Held off by the console until 23:00", "Display didn't answer", never Resting, "Turning off" until the Node carries the off out, and "Not heard from the Node") | Resting, DidNotAnswer, NotHeard, Unreachable, AdmittedEarlier, KeptOut, TurningOff |
| `FramePageHeader` | pages | The Frame page's header: its name (**Rename** is in More), its status chip with since when, `FindTheCause` when it needs a look, "Fed by Node 3f2a9c, HDMI 1" as a link, its wall when the house has more than one; Skip, Pause and More on one `ActionRow`; with Central's last read failed, Can't tell since that read and no link | Showing, Resting, NotShowing, CantTell, CauseNotKnown, NeedsANode, Phone |

### Members for the print look and room light

Built on `feat/print-look` ([0023](decisions/0023-print-look.md)) and reshaped on `feat/room-light` ([0028](decisions/0028-room-light.md)). Each says what a setting does in the owner's words and never works out a picture itself: the Node and the Player draw it.

| Member | Layer | Purpose | States |
|---|---|---|---|
| `FrameLighting`, `FrameLightingTab` | domain (`domain/frame-lighting/`) | The Frame page's **Lighting** tab ([0028](decisions/0028-room-light.md), replacing `FrameMat`), on the Position tab's live session (B4): the Node's `DrawnLine`, then Mat depth (a `Slider` in the contract's step, read "2.5 mm"), then one `FactGroup` per light, "Light 1" to the Frame's most: Kind (a `SegmentedControl`: Even wash, Far light, Close light, each with its help), Room light (a `Select` of House › Lights' room lights), "Lux at the Frame" (a `TypedNumber`), its reference ("Read with the light on at 100 %", or for a light a Sensor measures "Its Sensor read" with "Use its reading now (320 lx)"), a Far light's Comes from, Steepness and Softness, a Close light's Across, Up and Out (`TypedNumber`s in mm) and Inner and Outer beam; "Remove light N"; "Add a light" (disabled at the most, saying so; with no room light, a `LinkToOwner` to House › Lights); then **Paper**: Whiteness, Ink density (the Gloss and Matte presets), Paper profile (a `Select` of the list's names). Every limit and preset is `LIMITS` and `CONSTANTS` of `src/generated/contract.ts`; which reference a light takes, the words and the refusal words are `domain/frame-lighting/model.ts` (pure); the page reads the room lights (every 5 s while shown) and the paper profiles. The stories are screenshot whole (tag `full-page`) | Upgraded, LivingRoom, NoLights, NoRoomLights, Full, Disabled |
| `PhotoWallSettings` | domain | The Picture tab's Photo Wall (software) section ([console design §5](operator-console-design.md#5-the-frame-page)): Contrast, Colour temperature and Gamma, then the Display's light ([0028](decisions/0028-room-light.md)): a line saying the White pattern is the Display's own white for the paper match, **Matched light** (lux) and **Display black** (a percent of white), each a `TypedNumber` whose range is the contract's `CONSTANTS`, sent together through `light-edits`. Brightness, Saturation, Soft highlights, Black floor and the LUT left with 0028. Its own stories, since the whole tab's screenshot ends above it | PhotoWallSection, PhotoWallMatchedLight, PhotoWallNoSession |
| `RoomLights` | domain (`domain/room-lights/`) | House › Lights (`#/lights`, [0028](decisions/0028-room-light.md)), in light terms only (no integration, topic or entity name): Room lights as an `EntityList` (Name, How it is known: Reports itself, Measured by a Sensor or Always on; Colour, Now, Last heard; Change and Remove per row); Sensors likewise (Name, Where: wired to a Node or in the smart home; Reading, Last heard, Measures), with the placement note (where its light dominates, never facing the wall) and a link to the Nodes; "Add a room light" opens a `Dialog` (the id derived from the name; Measured by a Sensor or Always on; a light that reports itself is linked on its system's page and keeps its reporter when changed here; its colour source: typed in kelvin, its bulb's own (a light that reports itself) or a colour sensor (a measured or Always on light), with the kelvin it takes until its source says one); each light's `ColourLine`; Colour sensors (below); a Sensor is renamed or removed here; Remove is confirmed, and Central's refusal stays in the dialog in words. "Now" is the entry's words alone (`model.ts` `entryWords`), never worked out from when it was heard. The page reads every 3 s while shown (`usePolledRead`) | House, Empty, RemoveRefused, OffAndUnavailable, Phone |
| `HomeAssistant` | domain (`domain/home-assistant/`) | Settings › Home Assistant (`#/home-assistant`): the link as a `FactRow` (Connected, Connecting, "Not connected since …", Not started, "Not set up: …"); Galleria's version beside Central's as a `FactRow`, with "Update Galleria" (in HACS) while it is too old for this Central (Central's `galleria_view`, [runbook](runbook.md#room-lights-and-home-assistant)); Entities as an `EntityList` (Entity, Reports: "Light: …", "Sensor: …" or "Nothing yet"; Last heard; Link per row, those reporting nothing first); Link opens a `Dialog` (a light entity: a room light, which then reports itself; an illuminance entity: a Sensor, or a new one by name); Messages not recorded as an `EntityList` (Topic, Why in words, When). The page reads it and the house's lights every 3 s while shown | Connected, NotSetUp, Away, MessagesNotRecorded |
| `ColourLine` | domain (`domain/room-lights/`) | A room light's colour now and where it comes from ([0028's amendment](decisions/0028-room-light.md#colour-follows-home-assistant-2026-10-25)), one line per light on House › Lights and per Frame light on the Frame's **Lighting** tab (the owner's pick Q4 on the gate page, 2026-10-25, a current choice). Exactly one of: "following <source> 3,400 K" (the source's last stated colour: its bulb, or the colour sensor's name; a bulb's rgb as its colour swatch, `ColourSwatch`, with "following its bulb's colour"), "can't tell since 18:42 (keeping 3,400 K)" (its source said it cannot tell, or, as Central's doubt, "can't read since …" when Photo Wall cannot read its reports and "link closed since …" when its link closed; the last stated colour stays; the console's existing "Can't tell since …" of P4, never "held", which is Power's word), "typed 5,500 K" (typed by choice), "typed 5,500 K until its bulb says" (its source has never stated one; while it can't tell, "· can't tell since 18:42" follows, and nothing is "kept"), and, after any of them, "outside what the screen draws (drawn at 10,000 K)" when the kelvin is past the table's ends (the generated `CONSTANTS` of `contracts/kelvin.py`; the Node bounds it, the line only says so). A light's brightness line ("Now") gains the same "can't tell since …" and keeps its last stated words. Central gives the facts (`ColourLineView`, `central/room_light/views.py`: the colour, its source, following, typed or never stated, when, can't tell since); the console words them (`domain/room-lights/model.ts` `colourLineWords`) and names the table's end from the generated `CONSTANTS`, never choosing a colour itself | Following, CantTell, Typed, OutsideScreen |
| `ColourSensors` | domain (`domain/room-lights/`) | House › Lights' **Colour sensors**, beside Sensors: an `EntityList` (Name, Where: in the smart home; Colour: its last stated kelvin or "Not reported yet", with "can't tell since …"; Last heard; Followed by: the room lights whose colour follows it, or "No light"); "Add a colour sensor" opens a `SaveDialog` whose picker offers colour-temperature entities only (a Node's light meter is never one); Remove is a `RemoveDialog`, and while a light follows it Central's refusal stays in the dialog in words ("A room light takes its colour from this colour sensor. Change that light's colour first.") | Empty, Followed, CantTell |
| `SourcesInDoubt` | domain (`domain/room-lights/`) | The room lights in doubt, among Home's house cards and at the top of House › Lights, where a Frame's Find the cause lands (Central's errors, `central/central_errors/`): one `ProblemCard` per reference Central is in doubt of now, its subject the room lights it reports by name, its verdict the doubt's word and since when ("Can't read", "Can't tell", "Link closed"; `alarm` for can't read and link closed, `unknown` for can't tell), its cause and Central's own advice (`what_to_do`: which side to update, or what to check), "Until then, the Frames that use it draw with its last word.", "Open House › Lights", the Frames whose lighting names those lights as links, and the reference under Details. A failed read says so and keeps the rows last read: nothing is said to be fine before this read answered with none. Words in `model.ts` (`doubtVerdict`, `causeAndFix`, `subjectWords`); the read (`api.ts` `readCentralErrors`, every 5 s while shown) is one hook for both pages (`use-sources-in-doubt.ts`), so neither reaches a write; on House › Lights the link to that page is left out | NeedsAttention, CantRead, ReadFailed, ReadFailedKept, OnHouseLights, Phone |
| `PiLight`, `DrawnLine` | domain (`domain/room-lights/`) | A Node's page **Light** section: `DrawnLine` (whether the Node draws with the house's lights as they are now, Central's judgement: "Up to date", "Behind", "Not following", "Not reported", the last three banded), the Sensor wired to it (name, reading) and one field to add or rename it, Remove confirmed. `DrawnLine` is also the first line of a Frame's Lighting tab | (in the Hardware page) |
| `ColourSwatch` | pattern | Words about a colour after a small swatch of it (an svg rect, decorative): a bulb's rgb on a `ColourLine`. The words name the colour too ("Following its bulb's colour"), so colour is never the only signal; a kelvin, said in full by its words, has none. The CSS colour is the domain model's (`room-lights/model.ts` `colourSwatch`) | Colour, Words |
| `TypedNumber` | pattern | A measured value typed in a `Field` (lux, millimetres, a percent): the text stays as typed and is applied once it is a number in the range, the Field saying the range in the unit's words ("Above 0 lx to 200,000 lx") until then; a value changed elsewhere replaces what was typed. Replaces the lighting's and the Picture tab's two copies | InRange, OutOfRange, Millimetres, Disabled |
| `PaperProfiles` | domain (`domain/paper-profiles/`) | Settings › Paper profiles (`#/paper-profiles`): the paper profiles as an `EntityList` (Name, Added, Used by: the Frames whose paper uses it, or "No Frame"; Remove per row, confirmed in a `RemoveDialog`), "Add a paper profile" as a `FileChooser` (an ICC file from the paper's maker), and one live note with what the last Add or Remove came to: "Added …", or the refusal in plain words (not a colour profile, a colour profile but not for a printer and paper, larger than 8 MB; Remove: the Frames that use it, named). The page is a `PolledPage` (see [Live updates](#live-updates)) | Listed, Empty, Adding, AddRefused, Removed, Phone |
| `SaveDialog`, `RemoveDialog` (+ `useSaveNote`) | patterns | The one add, change and remove flow (House › Lights, Settings › Home Assistant, Settings › Paper profiles): the form in a `Dialog` with Cancel and one confirm button; busy while the save is on its way (it cannot be dismissed); a save taken closes it and the page reads again, with what was done as the page's note; a refusal stays in the dialog, in words, until the form is edited. `RemoveDialog` is its remove ("Remove <name>?", saying what is forgotten). Also the one confirm of every equipment write (one-pi-page): `danger` for what cannot be taken back; `ready` (the confirm waits until the form is complete: a typed handle); `finalFocus` (passed to `Dialog`); and an `Ended` answer, a write that ended with a result to read instead of closing: each item's lines, and with a `title` (the dialog then is its outcome) only what is left to do after them | Change, Remove, Ended, Typed |
| `PolledPage` | patterns | A page read again every few seconds while shown (House › Lights, Settings › Home Assistant, Settings › Paper profiles): loading until the first answer; a page that never read is a problem card with Try again; a read that failed after one succeeded keeps the last one under a line saying so (`nextRead` folds each read) | Loading, Failed, Read, Stale |
| `FileChooser` | ui | A button that opens the browser's file chooser: the native file input, hidden from sight inside a label drawn as a `Button`, whose ring shows its focus; it calls back once with the file chosen and empties itself, so the same file can be chosen again | Outline, Primary, Disabled |

### Members for configuration snapshots

Built on `feat/configuration-snapshots` ([0025](decisions/0025-configuration-snapshots.md)). The tabs' words are the [console design §5](operator-console-design.md#5-the-frame-page); each row's time is its entry's `at` (Central's clock), never the browser's, in the console's usual [time words](#units-times-and-numbers).

| Member | Layer | Purpose | States |
|---|---|---|---|
| `HistoryList` | patterns | A titled history of changes, newest first, grouped by day. Props: `title`, `intro`, `notice?` (a line above the days), `days` (each a `label` and its `rows`: `id`, `time`, `what`, `notKept`, `summary`, `details` as label and value pairs, `restore` as `disabled` with an optional `reason` and `link` (where it is put right), `session?`), `empty`, `busy` (a skeleton with `aria-busy` while nothing is read yet), `problem?` (a node above the days), `restoring` (the row being restored: every Restore waits), `onRestore?(id)` (optional: a row without `restore` shows no Restore, as `RebootHistory`'s), `onOlder?` ("Show older"). Each row's first line is its time, what changed and Restore (on a phone too, a 44 px target), then the summary, a disabled Restore's reason on its own line with its link, and Details. A row not kept is dashed and muted, never a severity colour; rows not kept from one session follow one another as one run: its newest shows and "Show N earlier tries from this session" opens the rest; a Restore reason every disabled row shares is said once above the days. `changedSummary` is every history's one summary rule: what differs from the row below, all of it for the oldest shown | Empty, Loading, Entries, Notice, RestoreDisabled, Restoring, Problem, Phone, SessionRun |
| `PictureHistory` | domain | The Picture tab's History: a Display's picture entries as `HistoryList` rows (each kind in words, display settings named from the tab's own read), Restore into the live picture session and what did not come back | Kept, NotKept, Unrecorded, Skipped, NoSession |
| `PositionHistory` | domain | The Position tab's History: a Frame's Position entries in the editor's pixels (the box's left and top and its size, how the screen hung; the lighting's mat depth and lights; the paper and the shares of the screen under Details), Restore into the live draft, and why an entry made for a screen hung another way (with the way to the Hardware tab) or another display cannot be restored. The oldest row shown says its position, how the screen hung and its mat and lights; a turn says "Screen turned: it hangs with its top to the right. Position kept: …"; any other row what changed, or "No change:" with its position | Kept, NotKept, ScreenSizeChanged, OtherDisplay, TurnedScreen, NoSession |

### Members for sign-in (3b-i, slice 1)

Built for [0035](decisions/0035-operator-sign-in-through-an-identity-provider.md). `Input` was not needed: token mode's field is the existing `TextInput`.

| Member | Layer | Purpose | States |
|---|---|---|---|
| `SignIn` | domain (`domain/operator-access/`) | The sign-in card, by the method Central states: a line while the page goes to the provider by itself, the provider's one button when there is something to say first, or the token field. Its notice sits inside the card | Leaving, Provider, ProviderOverlay, Token, NotAllowed, ProviderUnreachable, Loading, NoAnswer, Phone |
| `PeopleAndAccess` | domain (`domain/operator-access/`) | Settings › People and access: who is signed in, the provider the deployment set and its check, how long a sign-in lasts. Its rows are `SettingRow`s of kind `house` whose control is a read-only stated value; where nobody signs in (token mode, an open address, [0068](decisions/0068-an-address-that-asks-nobody.md)) it says so instead | Provider, TokenMode, OpenAddress, ProviderUnreachable, Phone |

### Members for Home (3b-i, slice 2)

Built for [0036](decisions/0036-home-frame-status-and-wall-actions.md). Each takes words and links already made: the status words come from `domain/frame-status.ts` ([§6](#6-status-and-severity)), and no member below works a status out.

| Member | Layer | Purpose and props | Stories |
|---|---|---|---|
| `Icon` | ui | One drawing by name ([§2](#2-foundations)). `name`, `size` (`text` or `tab`), and exactly one of `label` (an image to a screen reader) or `decorative` | Named, Decorative, All |
| `Skeleton` | ui | A grey block in the shape of what is being read, never a spinner over a blank page. `shape`: `block` (fills its box) or `line`. Decorative: the region that holds it says it is busy; it pulses unless the person asked for less motion | Block, Line |
| `usePhone` | ui (`ui/use-phone.ts`) | Whether the window is below the one switch, for what changes structure there: a primitive (`Menu`), or a page that shows another pattern (the Wall's list in place of its plan). A class is the way wherever a class can do it | none (a hook) |
| `WallTile` | patterns | One Frame on a wall, read-only. `name` and `href` (the name is the link, stretched over the tile, so a tap opens the Frame page), `chip` (severity and words), `line` (what it is doing, or null), `stale?` ("Can't tell since 21:04": the tile is sunk and dashed), `menu?` (its "More actions for <Frame>" `Menu`; none for a Frame in setup). Its status is the chip's words, never a colour of the tile | Showing, Resting, NotShowing, CantTell, NeedsALook, GettingReady, Setup, Stale, Phone |
| `WallMap` | patterns | One Wall as a named region: `name`, `room?`, `frames` (each a `key`, its top-left and size in millimetres, and its `tile`), `loading?` (skeleton tiles in the Frames' places), `below?` (the now/next strip). Drawn to scale from 640 px of its own width, each tile at its own text size inside the drawing; narrower (a phone) the tiles are two across, an odd last one alone on its row with its picture beside its words, and nothing scrolls sideways. A wall that cannot be drawn to scale (a Frame whose size is not known, two Frames on the same piece of wall, or a smallest Frame under 160 × 112 px) is drawn side by side instead (`scaledBoxes` answers why). Read-only; arranging is T6's | OneWall, TwoWalls, Empty, NotToScale, Loading, Phone |
| `NowNextStrip` | patterns (`wall-map.tsx`) | Under a wall: `now` ("Evenings · until 23:00", or "Nothing is scheduled") and `next` ("Mornings · 07:00") | with WallMap's |
| `StepProgress` | patterns | A long action across the network as its steps in order: `label` ("Restarting the Player on Node 3f2a9c") and `steps`, each a `label`, a `state` (`done`, `current`, `waiting`, `failed`), `at?` and `note?` (a failed step's reason; on the last step, done, what came of it when that is not what was asked). A step says its time when done, else "Now", "Not yet" or "Did not happen"; one polite line says what is awaited ("Waiting for “Starting up”.", "Finished."), left out with `told`, when a card beside the steps says why they stopped. Nothing reads as done before its report | Running, Finished, FailedStep, Phone |
| `OverrideBanner` | patterns | Something a person put in force over the schedule, with its way back. `kind` (required: `power-hold`, `takeover`, `pause` or `setup-hold`; also `data-kind`), `label` (the region's name; with two of a kind, theirs and their Frames), `title` ("Off · until 23:00", "Paused — by Matt until 22:04"), `action?` (its one way back, with `busy`), children (what it covers; a hold's rows each carry their own way back). A plain bordered region, its way back beside its words at any width, never a status colour: an override is not a problem. Every kind is drawn from live data (slice 3) through `OverrideBanners` | Default, Takeover, TakeoverUntilStopped, Pause, PauseUnderNightOff, Phone |
| `AppShell` members: `SectionMenu`, `BottomTabs`, `HouseWord`, `CentralWord`, `ReadStatus`, `WideOnly` | patterns (`app-shell.tsx`) | The parts of the shell the catalogue owns; the shell itself is still `Shell.jsx`. The top bar is one row at any width: on a phone Central's word shows only while something is wrong with it, and Log out is in the menu. `SectionMenu`: every place under its group's name, `layout` `rail` (beside the page) or `sheet` (the phone's menu, two columns of thumb targets). `ReadStatus`: nothing while reads succeed, else how old the page is and **Try again**. `BottomTabs`: the phone's navigation, `label` and at most four `tabs` (a link with `current`, or a button that opens the rest: More), pinned to the bottom below the switch and absent above it, `--spacing-tabs` high, each tab an icon over its word, the current one marked by weight and a bar as well as the accent. `HouseWord`: the house word as the one chip in the top bar on every page, a link to Home named "House: All good". `WideOnly`: something drawn only above the switch because the tabs carry it below (Home's **Show now**) | BottomTabsPhone, HouseWordAllGood, HouseWordNotShowing, MenuNeedsYou, MenuPhone, ReadFailed |
| `HomeBoard` | domain (`domain/home-board.tsx`) | T1 Home from Home's one document: `state` (`loading`, `error`, or `ready` with the document and `staleSince`), Central's time of the read (`now`), `onHold`, `ways` (each override kind's way back, for `OverrideBanners`), `everyday?` (the requests of the Frames, `askOn`, and `onAsk`, with the pause's length) and `toast?` (Never show's `UndoToast`). Regions, in order: House (the chip and the counts), a card per house trouble with its one link, **Frames that need a look** (`StatusRows`, in Central's order), the banners, Quick actions (above the walls, so All off is never a scroll away), each Wall (each tile's menu from `frameActions`, its request in the tile's `ask` slot). `more` is where the console's other reads add a house card (room lights in doubt, a photo library) | through Pages/Home |
| `CheckList` | ui | Which of several things, ticked and sent together by the button after it (a setting that acts at once is a `Switch`; a few short words side by side, such as days, are a `MultiToggle`): `label`, `items` (`id`, `label`), `checked`, `onChange`. The whole row is the target | Default, Disabled |
| `RowHead` | patterns | The start of a row in `StatusRows` and `QuestionRows`, so a thing reads the same in both: `name` with `href`, and `chip` | Default, LongName |
| `StatusRows` | patterns | Things that need a look, one row each: `title`, `rows` (each `id`, `name` and `href`, `chip`, `since?`, `note?` ("won't show at 07:00"), `way`, the one way on) and `onEmptied?`. No cause and no button; the host gives the words and the order. With no rows it draws nothing. When the focused row leaves by itself the focus goes to the heading, or with the last row to the host | ThreeWords, CauseNotKnown, WontShow, LongName, Interactive, Phone |
| `FindTheCause` | domain (`domain/find-the-cause.tsx`) | **Find the cause** ([glossary](#glossary)): `at` (Central's `cause_at`, or null) and the Frame's `name` (said to a screen reader: several stand on one page). A link to the page and part that state the cause, or the words "cause not known". `causeHref` beside it is the one place such a target becomes an address | Known, NotKnown |
| `FrameNotReached` | domain (`domain/frame-not-reached.tsx`) | Over a setting tab of a Frame Central can't tell about: "Not applied yet: this Frame can't be reached." and Find the cause. It names no layer | none of its own: `tests/browser/test_frame_view_words_browser.py` |
| `PiProgress`, `restartSteps` | domain (`domain/pi-actions.tsx`; the words `domain/restart-words.ts`, a reboot's steps and words `domain/reboot.ts`, the requests `domain/pi-asks.ts`) | What was asked of a Node, on its page alone, as `StepProgress`. **Restart Player**: sent once, then Asked, Stopped, Starting up, Running as Central records them; a failure or a request Central did not take is a card "Not restarted" with Retry (a new request), and the list stops at the step it stopped at; past Central's limit a card "Has not come back" offers Retry while the steps go on being read. **Reboot the Node**: a confirm dialog first (it cannot be taken back and blacks every Frame of the Node; nothing is sent or claimed while it is open), then Asked, Accepted, Online again as Central records them: it ends when the Node is on another boot, whatever its Frames do; a card, "Not rebooted", says why once ("The Node did not answer", "The Node could not reboot"); it is `RebootProblem`, the same for a reboot asked elsewhere. What was asked is kept outside the page (`pi-asks.ts`), so a request is still in progress after another section was shown | none of its own: held by `tests/browser/test_pi_asks_browser.py`, not by a story |
| `HomePage` | pages | `#/home`, the landing. Owns only what a press starts; its writes are handed in as one port (`HomeCommands`: hold, resumeSchedule, backToNormal and the everyday `FrameCommands`), so the page names no write route | HouseTrouble, NotShowing, TwoFramesOneNode, CauseNotKnown, HotNode, Restarting, WontShow, RoomLightInDoubt, Held, Loading, Empty, NoAnswer, Stale, Phone, Paused, PausedUnderNightOff, ShowNowRunning, SkipRequested, NeverShowToast, StaleNoActions |

Not built in slice 2: a Home template under `patterns/templates/` (Home is `HomeBoard`, a domain component).

### Members for Home (3b-i, slice 3): the everyday actions

Built for [0036's slice 3](decisions/0036-home-frame-status-and-wall-actions.md#as-built-slice-3): Skip, Previous, Pause and Carry on, Never show, Show now here… and Back to normal, on Home, the Frame page and the phone. What may be pressed is Central's alone (`FramePlace.can`): an action it does not offer is absent, never disabled, and while Home's read is not current only the links stand. Nothing is said as done until Home's document shows it.

| Member | Layer | Purpose and props | Stories |
|---|---|---|---|
| `frameActions`, `headerActions` | domain (`domain/frame-actions.ts`, pure) | A Frame's one list, in one order: Skip this photo · Previous photo · Pause for … or Carry on · Never show this photo (each only when `can` holds it), then Show now here…, Why is this playing? and Open Frame. `headerActions` splits it for the Frame page: Skip and Pause (or Carry on) as buttons, the rest in More, leaving out links to the page it is on | FrameActions, FrameActionsSecured |
| `frame-asks` | domain (`domain/frame-asks.ts`) | The console's requests of the Frames, kept outside the page (as `pi-asks.ts`): one request id per press, so a second tap sends nothing new; requested until Home's document shows the answer (the next photo presented, the pause in force or gone); a minute without it is late (`ACK_SECONDS`). `press` sends a press through the page's `FrameCommands`; `usePauseSeconds` reads the pause's length (#86) once | none (held by the browser tests) |
| `FrameAskSlot` | domain (`domain/frame-ask-slot.tsx`) | A request in progress where the Frame is drawn (a tile's `ask`, the Frame page's header): `AckBadge` "Sent, waiting for the Frame", "Presented · 21:04", or an inline `ProblemCard` ("No answer", "Not done") with **Try again** where trying again can help | through WallTile's Requested, Presented, Refused |
| `everyday-words` | domain (`domain/everyday-words.ts`, pure) | Every word of the actions: the labels, Central's refusals (`REFUSAL_WORDS`, an exhaustive `Record` over the contract), the toast's words, who did it (`actorWords`) and a photo in words ("Photo from 3 Mar 2025") | none (pure) |
| `OverrideBanners` | domain (`domain/override-banners.tsx`) | Every override kind the host has a way back for, from Home's document by `overrideView`: a hold (Resume schedule), a pause (Carry on), a Show now (Back to normal). Home and the Now page draw the same takeover banners. A refused way back stays under its banner with words | through Pages/Home and OverrideBanner |
| `NeverShowList`, `useNeverShowToast` | domain (`domain/never-show-list.tsx`) | The list as `MediaCard`s, newest first: the one photo drawn whole, "Photo from 3 Mar 2025", "Added Tue 21:04 by …", **Show again**; loading, error and empty states; focus to the next card's button, or the heading, when a card leaves. `useNeverShowToast`: Never show's toast with **Undo**, for Home and the Frame page alike | Ready, Empty, Loading, Error, ShowAgainToast, Phone |
| `NeverShowPage` | pages (`pages/never-show-page.tsx`) | `#/never-show`, Show › Never show list. Show again is optimistic with Undo; a refusal puts the card back with words | through NeverShowList |
| `WallTile` `ask`, `UndoToast` above the tabs, `MediaCard` one photo whole | patterns | The tile's slot for a request in progress; the toast sits above the phone's bottom tabs and its Undo is optional (the "undone" line); a one-photo mosaic is drawn whole (`object-contain`) so the photo is recognisable | WallTile: Requested, Presented, Refused, PausedShowing; UndoToast: Phone, Undone; MediaCard: OnePhotoWhole, DeletedInImmich |

### Members for the live map (3b-ii)

Built for [0039](decisions/0039-the-live-map.md): each Home tile, and the Frame page's header (#106), shows the photo its Node says it presents, cropped as the Frame crops it. The console draws what Central serves and judges nothing: Central serves `presenting` only while the Frame shows, and the crop is the window the Player stated, never worked out again here (`contracts/photo_crop.py` stays its one home). The picture never runs ahead of the Node's statement ([P4](#1-principles)), and no label says "live view", "on screen" or "thumbnail".

| Member | Layer | Purpose and props | Stories |
|---|---|---|---|
| `PresentedPicture`, `presentedState` | domain (`domain/presented-picture.tsx`) | The one place a Frame's presented fact becomes a picture. `presentedState(status, presenting)`, pure: `presenting` when Central serves one, `unknown` for Can't tell (dashed), `setup` for a Frame being set up (no picture region), else `nothing` (solid sunken). `PresentedPicture`: `name`, `status`, `presenting`, `stale?` (Home's read not current: the last picture faded), `place` (`tile`, decorative and filling its box; `header`, 96 px high, named "What Hall presents now" with the photo "a photo", with "Presented since 21:04" by the show clock, "Nothing presented" or "Can't tell"), `now`, `shape?` (the Frame's shape as it hangs, for the empty shapes, since only a statement names the shape the Player draws; 16:9 when neither is known), `thumbnail?` (the catalogue's local pictures). A picture Central does not serve says "Photo not available" in the Frame's shape. A video's still is named "a photo" too: the statement carries no kind | Header, HeaderNothing, HeaderCantTell, HeaderNotAvailable, Tile, TileStale |
| `thumbnailHref` | domain (`domain/thumbnail.ts`) | The console's one address of a photo's picture: Central's same-origin thumbnail route, never an Immich address. The Never show list uses it too | none (pure) |
| `useLoadedSrc` | ui (`ui/use-loaded-src.ts`) | The newest `src` that has loaded and decoded, the previous one kept until then, and whether the newest failed (after one retry past a 503's `Retry-After`). Knows no Photo Wall word. It is what keeps the old photo until the new one can be drawn whole | none (a hook) |
| `WallTile` `picture` | patterns | The Frame's picture: on a Wall drawn to scale it fills the tile's box, with the words on a compact opaque strip along its foot (the name and chip on one row, the line beside the request, each where it fits, one line of words), so the photo's middle stays in view, and the menu on its round backing; not to scale (a phone) it sits at the top, edge to edge at the Frame's shape, with the words beneath. Absent: the tile as built | Presenting, PresentingPortrait, SkipWaiting, SkipPresented, NothingPresented, NotShowingNothingPresented, PhotoNotAvailable, CantTellPicture, StalePicture, PausedPicture, PhonePicture (the pictureless stories stay) |
| `WallMap` `data-scaled` | patterns | Marks its drawing to scale, so a tile places its picture and strip by a CSS variant: no second tile and no new prop. Two across, a row aligns to the top, so a landscape tile beside a portrait one is not stretched | OneWallPictures, TwoWallsPictures, PhonePictures, NotToScalePictures |
| `FrameTile` fluid, `empty`, `faded` | patterns (`crop-thumb.tsx`) | Still the one drawing of a Frame filled with a photo cropped as it crops it, now on Home too: a fluid width that takes its height from the shape, so the box has its size before the image loads; `empty` `unknown` (dashed), `nothing` (solid) or `loading` (the first picture still loading), named on its root as `data-empty`; `faded`. Fluid, its box draws its edge (a WallTile's border and corners): it draws no border of its own, and `unknown` is a dashed outline inset in it | Fluid, Nothing, Unknown, Faded |
| `EntityHeader` `picture` | patterns | A picture with the name: on wide screens just after the column of title, status and identity facts (never pushed to the far edge, and never setting the header's height apart), small beside the name on a phone, so the page's own content starts on the first screen; pages never style it | WithPicture, WithPicturePhone, NothingPresented |

Home is read at once on each event of its changes stream (`homeApi.js` `watchHome`, opened by the snapshot's provider while signed in and the tab is visible, and read again on every reopen) and every 5 s for the rest ([§5](#live-updates)). Never show from a tile or the header names the photo the person sees: the presented one while Central serves it, else the plan's.

### Members for Hardware and a Node's page

Built for Hardware (`pages/hardware-page.tsx`, `#/hardware`) and a Node's page (`pages/node-page.tsx`, `#/hardware/<device-id>`), [0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-steps-5-and-6). The rules they hold:

- **One statement, one place.** A part's word stands in its own section only; another section that depends on it says "See Player".
- **Nothing is worked out in the console.** Each word is what the part stated; whether it needs a person is Central's one answer (`needs_you`, [§6](#6-status-and-severity)).
- **No Frame word on Hardware.** A Frame's name is a link to its page.
- **A fix is a button only where Photo Wall can do it;** otherwise the sentence says what to do by hand.

The pages themselves have no story: they read routes a story cannot serve, and the browser tests hold them (an axe run included). Each dialog is `SaveDialog` on `Dialog`, and every write reaches it as one port (`domain/equipment.ts` `PiWrites`, `PortWrites`), so no member names a write route.

| Member | Layer | Purpose and props | Stories |
|---|---|---|---|
| `Buttons` | ui (`ui/stack.tsx`) | What can be done here, side by side; on a phone one under the other, each the full width. The one home of that rule: `LayerStatus`'s action, Light Sensor, the danger zone | none of its own |
| `LayerStatus` | patterns | `title`, `name`, `chips`, `receipt` ("Stated 21:04"), `says` (sentences, each with its links), `action` (the one button), `details`, `children` (facts, a request in progress), `inside` (the `LayerStatus` of a part plugged into it, behind a rule, quieter and drawn last), `loading`. Its Details are named for it ("Details of Display on HDMI 1"). Knows no Photo Wall word | Patterns/LayerStatus: Well, TwoFaults, Nested, WithAction, WithRequest, CantTell, Loading, Phone |
| `HardwareList` | domain (`domain/hardware-list.tsx`) | The Nodes in three groups (Feeds a Frame, Feeds no Frame, Retired), worst first: the Node's reach, then a chip per thing to know ("Player: Not responding", "HDMI 1: Disconnected"), its Frames, its version; a quiet row is one chip | Domain/HardwareList: Mixed, AllWell, CentralAtFault, CentralNoAnswer, Stale, Empty, Loading, SpareOffline, OlderRelease, Phone |
| `CentralLayer` | domain (`domain/central-layer.tsx`; its words `domain/central-words.ts`) | Central as it states itself, above the Nodes; the top bar's Central mark says the same word and links here. With Central away its words come from `/healthz`, or "Central did not answer." | Domain/CentralLayer: Working, Starting, Loading, NoAnswer, DatabaseAway, SchedulerStopped, JobFailing, BackgroundStopped, NodesUnreachable, HubNotSetUp, PlanningLeftOut, NoInstructions, Behind |
| `NodeLayer` | domain (`domain/node-layer.tsx`; its words `domain/node-words.ts`, a reboot's `domain/reboot.ts`) | The Node: whether Central reaches it, Healthy or each thing wrong with a sentence, how far its start got, its kind and version, **Reboot the Node**, a newer release with **Install v0.62.0…** (`nodeUpdate`; `InstallDialog`, the one Releases opens too), and its newest reboot or Install as `StepProgress`. Under Details its identity and its readings, as values with no verdict | Domain/NodeLayer: one per state, Phone |
| `PlayerLayer` | domain (`domain/player-layer.tsx`; its words `domain/player-words.ts`) | The Player's state, its notes, **Restart Player** while the Node is reached and has spoken of its Player | Domain/PlayerLayer: one per state, Phone |
| `PortLayer`, `DisplayLayer` | domain (`domain/port-layer.tsx`, `domain/display-layer.tsx`; their words `domain/port-words.ts`, `domain/display-words.ts`) | An HDMI port with its Display nested inside: connected or not, the Frame it feeds as a link, one line on why nothing is drawn, since when by the Node's clock and what to do; the Display's own last answer, "when last asked". Read-only for the connection (P1: the Frame's Hardware tab is the binding's one home) | Domain/PortLayer and Domain/DisplayLayer: one per state, Phone |
| `NodeHeader` | domain (`domain/node-header.tsx`) | The Node's name as the page's heading, the way back, and **Name this Node…** or **Rename…** (`NameNode`, `domain/node-name.tsx`: a `SaveDialog`; empty takes the name back); "Retired 3 d ago"; "Can't tell since 21:04: Central did not answer." | Domain/NodeHeader: Named, Naming, Retired, CentralAway |
| `DisconnectDialog` | domain (`domain/hdmi-port.tsx`) | The Frame page's Disconnect, a plain confirm ("Disconnect Kitchen"): the request is captured when it opens (`disconnectRequest`: the Frame, its port, the Scenes on it, the Node's other Frames) and says what it loses, `writes`, `refresh`, `onClose(taken)`, `finalFocus` | Domain/DisconnectDialog: Open, Ended |
| `RetireDialog` | domain (`domain/node-equipment.tsx`) | **Retire Node…** in the danger zone of a Node that feeds no Frame, with or without a Player: `SaveDialog danger`, its confirm ("Retire Mantel Pi") `ready` only once the Node's name is typed; `finalFocus` required: the page's heading, since the button goes with the write | Domain/NodeEquipment: Retire, RetireTyped |
| `DisconnectAllDialog` | domain (`domain/node-equipment.tsx`) | **Disconnect every Frame…** in the danger zone of a Node that feeds a Frame, followed by "Retire is offered once this Node feeds no Frame.": disconnects each Frame in turn and ends with the count in its title, each Frame's result and, when some were not, how to go on (`SaveDialog`'s `Ended`); `request` (from `disconnectAllRequest`), `writes`, `refresh`, `finalFocus` (required) | Domain/NodeEquipment: DisconnectAll, DisconnectAllEnded |
| `OwnShow` | domain (`domain/own-show.tsx`; its page part `pages/own-show-section.tsx`) | The Node's everyday photos ([0063](decisions/0063-a-pi-keeps-a-show-of-its-own.md)): the Photo source and how long each photo shows, each a `SettingRow` saved on change, then one line on how the Node gets on by its own word ("Holds 24 photos", "Not sent to the Node yet", "Can't reach the photo library. It keeps showing 24 photos.") | Domain/OwnShow: Default, None, NoSources, NotSent, LibraryAway, NotReported, NotSaved |
| `FrameQueue` | domain (`domain/frame-queue.tsx`, words in `frame-queue-words.ts`; its page part `pages/frame-queue-section.tsx`) | **Up next** on a Frame's Overview ([0067](decisions/0067-a-node-plays-its-own-queue.md#central-and-the-console)): the photo up now and the ones that follow as `RecordRows` with their pictures, each with who put it there and what stands in its way, and a menu (Show it next, Move up, Move down, How long it shows…, Take it out with Undo); **Skip**, **Add photos…** (a `Sheet` with a `MediaGrid` that is picked from), and Show another Photo source… with its `OverrideBanner` and **Back to normal**. Absent for a Frame whose Node has no Photo source | Domain/FrameQueue: Default, ShowNow, ShowNowGettingReady, ShowNowSuitsNothing, Waits, LibraryAway, NodeMissed, Empty, NotReached, Loading, CentralAway, Stale, Phone |
| The count | `domain/needs-you.ts`; drawn by `patterns/app-shell.tsx` | "1 needs you" beside Hardware in the menu; the number on More on a phone, beside the icon ([§6](#6-status-and-severity)) | Patterns/AppShell: MenuNeedsYou, MenuCantTell, BottomTabsCount, BottomTabsCountMany |

### Members for the measured display setup

Built in [#176](https://github.com/mcurcio/photo-wall/pull/176) ([0041](decisions/0041-display-setup.md)). The Picture tab offers **Measure with the meter** when a meter is sending pictures; the words' one home is `domain/display-setup.ts`.

| Member | Layer | Purpose | States |
|---|---|---|---|
| `MeterGrid` | patterns | The meter's picture as a grid of shaded cells (24 x 18), one button per cell; the person taps the grey card's cells. Props: `label`, `rows` (each cell a shade 0 to 4 and whether it is clipped), `chosen` (cell indexes), `onToggle`, `disabled`. Clipped cells show in the notice colour; chosen ones carry the accent outline | NothingChosen, CardChosen, Disabled |
| `MeasuredSetup` | domain (`domain/measured-setup.tsx`; its reads `displaySetupApi.ts`) | The measured pass: place the meter and card (`MeterGrid`, Start measuring), the run's steps as `StepProgress` with Stop, then Shadows (the Gamma slider on the Grey ramp) and the Check, ending in the session's Done or Revert. A failed or stopped run is a `ProblemCard` ("Setup stopped" with the reason in words) above Start measuring | Place, NoMeter, Measuring, Shadows, Stopped |
| The status line | `domain/display-setup.ts` `statusLine` | "How it was set up" on the Picture tab, from Central's Found records alone: "Measured · display needed no correction · 6 lamps learned · daylight learning", or "Set by eye", or "Not set up yet" | Its unit tests |

### Members for setting up a Frame by eye

[0048](decisions/0048-setup-by-eye.md), [0066](decisions/0066-setup-as-a-toolbox.md). A step's words, buttons and sample pictures have one home, Central's setup file (`central/frame_setup/setup.json`); how a tool stands, how it ended and why it can't start, another, `domain/frame-setup/words.ts`.

| Member | Layer | Purpose | States |
|---|---|---|---|
| `TaskList` | patterns | The parts of one job (GOV.UK's task list), each a row to press, in any order and again: `label`, `tasks` (`id`, `name`, `state` in words, `severity`: `ok` done, `todo` not yet, `unknown` a guess that needs nothing now, `notice` it stopped, none for something to do any time; `disabled`, with when in `state`), `onOpen`, `disabled`. On a phone the state stands under the name. No percentage, no Finish; the way on is the page's one button | EveryState, Busy |
| `MatchPad` | patterns | Two buttons tall enough to press without looking, since a match is judged with the eyes on the wall, then any that ends it: `label`, `choices`, `onPress`, `disabled` until the Frame shows the last press, `narrowed` (0 to 1, how far it has closed in) | Ready, Waiting, WithAnEnd |
| `ScreenSketch` | patterns | What the Frame should look like now, beside what it looks like when something is off: `label`, `pictures` (`caption`, `view`, `boxes` in the screen's pixels: `lit`, `card`, or `mark`, a dashed line drawn on the phone only). Shades are exaggerated; the Frame itself is judged | RightAndWrong, OnlyRight, CloseUp |
| `PlacePicker` | patterns | Where something is around a thing: eight arrows around `middle`; `label`, `onPick` (degrees clockwise from above), `disabled` | Default, Waiting |
| `FrameSetup` | domain (`frame-setup.tsx`) | **Set up** and the Frame's name, on Overview: every tool in three `TaskList`s (The TV, Photo Wall, Look and check), one button that follows the first evening (**First evening: go on with Greys** · **Carry on**), what the last tool ended as, a hold in force (`OverrideBanner` kind `setup-hold`, **Back to as set up**), **Looks off right now**, and what a light that changes does to a match (its line says it and opens to the choice) | New, Partly, Mixed, ByDay, CarryOn, JustEnded, Unsure, GreysOff, Unproved, TooLight, Held, LightsIgnored, Finished, NoDisplay |
| `SittingStep` | domain (`sitting-step.tsx`) | One step, alone on the tab and dark: its title with **Stop for now**, its place on the first evening, what to do, what the Frame should look like (`ScreenSketch`), its one control, whether the Frame shows it. A match that started again says which light changed and how, with **Carry on where I was** under it. Lamps to switch by hand stand first, alone; a lamp that has not followed offers I switched it, They share one switch, Skip this one | Settings, Look, Fix, WhichLights, Pad, StartedAgain, PadWaiting, WhereIsIt, NextLamp, LampStuck, SwitchByHand, Difference, WhichLamp, NotShown, Refused |

### Later patterns (props written when their delivery starts)

| Pattern | Purpose | Delivery |
|---|---|---|
| `OverrideBanner` | Built ([above](#members-for-home-3b-i-slice-2)); its takeover and pause kinds are drawn from live data in slice 3 | 2a (power-hold); 3b-i |
| `TimelineLane` | Built in 2a and 2b as `WeekCalendar` (above) | 2a |
| `SaveBar` (the Schedule's pairs) | Built in 2b as Save (from the next window) / Save and apply now on the editor's bar of delivery 4 | 2b |
| `WallMap`, `WallTile` | Built read-only for Home ([above](#members-for-home-3b-i-slice-2)), with what the Node presents on each tile ([above](#members-for-the-live-map-3b-ii)). Still to come: the editable canvas of T6 | 3b-i (status and actions, built); 3b-ii (what the Node presents, built); 6 (T6) |
| `IncludeExcludePicker` | Photo source filters paired with excludes | 4 |
| `Checklist` | Steps from real checks: T7's body and a settings area's live checks | 3 (Integrations); 6 (T7) |
| `StepProgress` | Built ([above](#members-for-home-3b-i-slice-2)); Updates' per-Node progress reuses it | 3b-i (G3, built); 7 (G6) |
| `AppShell` | Bottom tabs and the house word are built ([above](#members-for-home-3b-i-slice-2)); so is the rail (`SectionMenu`); what holds them is still the legacy `Shell.jsx` | 3b-i |
| `LogView` | A Node's log, following live | 7 |

## 5. Interaction rules

### Save models

The models are defined here; [§8](#8-concept--ux-translation) alone assigns one to each concept.

| Model | Behaviour | Patterns | Prior art |
|---|---|---|---|
| **Live** (then Done or Revert) | Every change goes to the real display at once; **Done** unlocks only when the Node acknowledges presenting the latest change; **Revert** restores the last kept values; leaving asks Keep or Revert; the session expires if the console goes away | `LivePreviewEditor`, `AckBadge`, `LeaveGuard` | Apple HIG Displays |
| **Autosave** (with Undo) | Saved on change (debounced for text, on release for sliders); `UndoToast` for 10 s; the row shows saving → saved | `SettingRow`, `UndoToast` | iOS Settings; Material snackbar |
| **Save** (from the next start) | **Save** applies from the next start ([requirements](requirements.md#live-media-compatibility-and-preparation)); **Save and apply now** restarts what is playing | `SaveBar` | Polaris contextual save bar |
| **Schedule** | Applies to future blocks; if the current block changes, choose **Change now** or **From the next block** | `SaveBar` | Calendar "this event / following events" |
| **Action** | A command that acts at once (Skip, Show now, All off, Restart). Reversible actions offer Undo or their own way back (Back to normal, Resume schedule); irreversible ones confirm first; device actions show `AckBadge` until acknowledged | `Button`, `QuickActionSheet`, `UndoToast`, `ConfirmDangerous` | Gmail undo send |

Live changes to equipment do not conflict with the next-start rule, which covers authored content only.

### Confirmation and destructive actions

- Confirm only what cannot be undone (Retire a Node, Restore a backup, Remove from Home Assistant, Delete a Scene in use). Everything undoable acts at once and offers Undo: never confirm and also offer Undo.
- Irreversible actions sit in a danger zone at the bottom of the last tab or area, red only there.
- The confirm button repeats verb and object; the dialog states the consequence in one sentence. Restore shows a preview of what changes first (GOV.UK "check answers").

### Feedback timing

| Wait | Feedback |
|---|---|
| < 100 ms | none |
| 100 ms – 1 s | the control shows busy (button spinner, row "Saving…") |
| 1 – 10 s | `Skeleton` in the region, or `AckBadge` "Sent, waiting for the Frame" |
| > 10 s or across a reboot | `StepProgress` with a time per step; the user may leave and come back |
| No answer by the action's deadline | the error template, with Retry |

(Nielsen's response-time limits.)

### Live updates

- Every view updates by push; there is no **Refresh** button anywhere (design §9). The exception, recorded where it applies: House › Lights and Settings › Home Assistant (every 3 s while shown) and Settings › Paper profiles (every 10 s) are each a `PolledPage`, read again on that cadence and after each change; a Frame's paper profile picker reads the list when the Lighting tab opens; the room lights in doubt, on Home and on House › Lights, read every 5 s while shown. **Home** is pushed for a Frame's picture and word, and read every 5 s for the rest ([0039](decisions/0039-the-live-map.md), closing [0036](decisions/0036-home-frame-status-and-wall-actions.md#homes-read)'s finding F2 for those two facts): Central says when a Frame's presented photo or its word changed, and the console reads Home's one document at once; it is also read with the snapshot every 5 s, at once after an action, and always with `If-None-Match` so an unchanged wall costs no body; every chip in the console reads that document. The other pages read the snapshot every 5 s, and the top bar says nothing while that works: `ReadStatus` draws a line under it only when a read failed ("Not updating. This page is from 40 s ago." with **Try again**). The sign-in dialog, while it is shown over an open console in provider mode, reads the session every 2 s so that a sign-in finished in another tab closes it; People and access reads once when it opens. Polling these pages rather than pushing is the console lane's choice for the room-light delivery ([0028](decisions/0028-room-light.md)), pending the owner's confirmation. A view whose push stream drops keeps its data greyed with "Can't tell since …", not a reload prompt.
- An update never moves what the user is pointing at: a list re-sorts only when the pointer leaves it or after an action.

### Optimistic and confirmed state

- **Optimistic** (new value at once, rolled back with an inline `ProblemCard` on error): anything Central alone decides: names, toggles, Never show, Groups.
- **Acknowledged** (shown as requested until each device acknowledges): anything a Node or display must do: Position, Picture, Copy to other Frames (per Frame), power Test, Restart, Skip. The console never shows a request as done (P4).

## 6. Status and severity

The six status words are the domain's verdict on a Frame's live health ([0019 decision 8](decisions/0019-first-principles-console.md#decisions-proposed)); 0018's severity scale stays as it is. This section is their one home.

| Word | Meaning | Severity | Order (worst first) |
|---|---|---|---|
| **Not showing** | Should be showing and isn't. | `alarm` | 1 |
| **Can't tell** | No report since [time], or Central cannot reach its Node. No guessing ([U6](requirements.md#failure-visibility-and-recovery)). | `unknown` | 2 |
| **Needs a look** | Playing, but degraded: old photos, Immich unreachable. Or dark on purpose with something wrong, such as a cable that is out at night. Can wait. A Node that is hot or low on storage is Hardware's to say, never its Frames'. | `notice` | 3 |
| **Getting ready** | Starting, updating or downloading. It will show photos by itself. | `notice` | 4 |
| **Showing** | Its Player reports that the picture is on the screen. (It cannot see a display someone switched off with the remote.) | `ok` | 5 |
| **Resting** | Dark on purpose: Night off, a hold (All off), a power test, or nothing is to play on the Frame now (no Scene targets it, or its Scene blacks it: "Nothing to show right now"). Nothing wrong. | `ok` | 5 |

- **The house word** is the worst Frame word by this order; when every Frame is Showing or Resting it is **All good** (design §9). A house problem (Central can't reach any Node, no photo library answers, Central's scheduler failing) speaks a word for the house too, and the Frames it explains have no row of their own, so one cause is one card. This order is a decision of this document: it ranks Can't tell above Needs a look because a silent Frame may be dark. It is the domain's order over words and differs on purpose from `WORST_FIRST` in `tokens.ts`, which orders severities for lists.
- **Who decides the word:** Central, for every Frame and for the house ([0036](decisions/0036-home-frame-status-and-wall-actions.md#the-decision-table): `central/frame_status/policy.py`, one table, first match wins). The console never works a word out.
- **A failure during intended darkness** reads **Needs a look**, with its row at once, until the display is next due on; from then it reads **Not showing** (0036, finding F1; owner, 2026-11-22). "Not showing" means should be showing and isn't, which is false at 02:00 under Night off. The row says when it will matter: "won't show at 07:00". A display that should be off and did not answer, or shows another input, is Needs a look too, and never Resting.
- **A paused Frame reads Showing**, with "Paused until 22:04" on its line, never Resting: it holds a lit photo, so it is not dark (0036, finding F3; owner, 2026-11-22). Pause itself is slice 3; the word is decided now.
- **Where it lives in code:** `src/domain/frame-status.ts`, the one module that words Central's codes: the six words (`STATUS_WORDS`), an exhaustive `Record<StatusWord, Severity>` (`STATUS_SEVERITY`), the order (`WORST_FIRST`), the house word's words, each house trouble's sentence and the chip (`frameChip`). Every vocabulary is an exhaustive `Record` over the generated contract's union, so a code Central adds and the module does not word fails the typecheck. It emits the existing `Verdict` branded as a status verdict (`StatusVerdict`), which only that module can construct, so a domain component that shows live Frame health cannot pass free text. A status Central has not served (no read yet, or the read failed) is drawn as Can't tell, never guessed. The design layer stays free of Photo Wall concepts.
- **Setup is not status:** the scale's `todo` marks unfinished setup (no Node yet, Position not checked); it appears as a setup step or a `todo` chip with its own words, never as one of the six. A Frame's chip is drawn the same way everywhere (`domain/frame-status.ts` `frameChip`): "Needs a Node", "Display changed" and "Check its Position" are `todo`; a Node just enrolled with no report yet is **Getting ready**. A Frame in setup does not count toward the house word.
- **The word and the way on, never the cause** (owner, 2026-12-11: "1. A"; [0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part)). A Frame view (Home, the Frame's page, the Wall, Show now) says the word and since when. Beside Not showing, Can't tell and Needs a look, Home and the Frame's page add **Find the cause**, or "cause not known" when nothing states one. The layer that states the cause words it, with the fix. No Frame view names a Node's part, its health or a fix.
- **One chip:** `StatusChip` (through `HealthBadge`) is the only thing that draws a severity colour on text; rows may add a severity bar for `notice` and `alarm` only.
- **One colour meaning:** severity colours mean status; the accent means "you can act here" and never status; there is no decorative colour (S3).
- **Never by colour alone:** the word is always present (WCAG 1.4.1).
- **Other domains** (Nodes, Photo library, Integrations) speak their own plain words on the same scale and chip.
- **Hardware's colours follow `needs_you`.** Central serves the one list of what needs a person (`central/fleet/needs_you.py`). A state it lists is `alarm` or `notice`; the same word not listed is `unknown`: Disconnected on a port with no Frame, Offline for a spare. A good word (Online, Healthy, Running, Connected, On) is `ok`; Starting and Starting up are `notice` and never counted.
- **The count** ("1 needs you") is of rows, not faults: each Node with at least one entry, plus Central if it has one. It is not a live region, and no Frame is counted, so it and Home's word may differ. With Central away it reads "Can't tell".

## 7. Content and voice

### Glossary

The object labels (House, Wall, Frame, Display, Node, Photo source, Scene, Schedule) and their domain terms are the [object model](operator-console-design.md#2-the-object-model); new terms are [design §3](operator-console-design.md#3-new-terms). This table adds the words for verbs, states and parts.

| UI says | Domain term (code) | Notes |
|---|---|---|
| Playing now | Run (active) | |
| Show now | Activation request (overlay Run) | |
| Fed by Node 3f2a9c, HDMI 1 | Binding of a Player Output | |
| HDMI port | Output | |
| Position | Calibration (geometry) | |
| Picture | Calibration (photometric), display settings | |
| Lighting (on Position) | `FrameLighting` on the Frame's binding (`contracts/frame_lighting.py`) | its lights are Even wash, Far light, Close light (`wash`, `far`, `close`) |
| Room light; Sensor | room light and its reporter; Sensor (`central/room_light/`) | "Always on" is a room light nobody reports (`fixed`) |
| Colour sensor; its colour source | `ColourSensor`; a light's `colour` (`typed`, `its-bulb`, `colour-sensor`) (`central/room_light/model.py`) | a colour sensor gives a colour temperature only, never brightness; "its bulb's own" is a light that reports itself |
| Matched light; Display black | `DisplayLight` (`matched_lux`, `black`) | never "Panel black": Panel is a bare word |
| Find the cause; cause not known | `FrameStatus.cause_at` (`central/frame_status/model.py` `CausePlace`) | the link from a Frame that needs a look to the page of the layer that states the cause; the words in its place when none does |
| Presented; Sent, waiting for the Frame | Display Host's presentation acknowledgement ([U9](requirements.md#failure-visibility-and-recovery)) | never "on the display": the panel's pixels are a separate observation |
| Player | the Player layer of a Node (`contracts/layers.py` `PlayerWord`) | Starting up, Running, Not responding, Stopped, Can't tell; "Restart Player". Never for the box |
| Node | the hardware behind the Displays (`contracts/node_state.py` `NodeState`) | Online, Offline, Can't tell (whether Central reaches it); Healthy, Starting, Too hot, Low power, Storage low, Clock not set, Could not start fully, Part of its software stopped. Raspberry Pi 5 is its kind, never its name |
| Mantel Pi; Fireplace Node; Node 3f2a9c | the Node's name (`central/fleet/node_names.py`, [0062](decisions/0062-a-node-has-a-name-people-use.md)) | the name a person gave it, else the Frames it feeds, else its serial's; served by Central. Where a Frame could be meant too it is said with its kind, "Node Mantel", and a Frame likewise, "Frame Mantel" (`nodeSaid`, `frameSaid`, [0064](decisions/0064-every-place-says-the-name.md)); never an id: "Unknown Node" for one the console has not read |
| Everyday photos | `OwnShowChoice` (`central/own_shows/model.py`) | the Photo source a Node picks its photos from; never "own show", "fallback", "Content" or "standalone" |
| Up next | a Frame's queue (`central/node_queues/model.py`, `contracts/node_queue.py`) | what is up and what comes next on a Frame; "picked by the Node" or "added by Anna"; an item is a photo, never an "item" |
| HDMI port's state | `PortState` (`contracts/node_ports.py`) | Connected, Disconnected, Can't tell; then one line on why nothing is drawn |
| Display's state | `DisplayState` (`contracts/node_ports.py`) | On, Off, On another input, Not responding, Can't tell; always "when last asked" |
| Central's state | `central/fleet/central_layer.py` | Working, Starting, or the fault by name; on Hardware and the top bar |
| Needs you | `needs_you` (`central/fleet/needs_you.py`) | what a person must see to; "1 needs you" counts Nodes and Central |
| Version | Node release | "Version v0.52.0" on a Node |
| Last heard 21:04 | Central's time of its last successful read of that Node | Central's read time (the Node's page and the Frame's Power tab read the same served value) |
| Details | evidence, truth kind, layer | the only place internal words appear |
| History | picture history (by Display), Position history (by Frame) ([0025](decisions/0025-configuration-snapshots.md)) | never "log", "audit" or "snapshot" on a tab; "configuration snapshot" is the owner's word for one Frame at one time, read by the agent |
| Tried, not kept | a sent draft entry (`sent-draft`) | values that reached the wall while tuning and were never kept by Done |
| Put back | a sent back entry (`sent-back`) | the wall returned to the kept values after Revert or leaving the tab |
| Kept (Done) | a kept entry Done wrote (`kept-done`, `kept-saved`) | the values Done kept |
| Kept (Copy from another display) | a kept picture entry Copy wrote (`kept-copied`) | another display's values copied here |
| Kept (screen size changed) | a stored kept Position entry a Frame profile change wrote before [0030](decisions/0030-frame-box.md) (`kept-profile-changed`; nothing writes it now) | the Frame's screen size changed; its position was kept as it was |
| Kept (screen turned) | a kept Position entry a turn wrote (`kept-turn-changed`) | the screen was turned on the Hardware tab; the position was kept |
| Not moved | a Position change the live session refused (a box cannot leave its screen, so never for that, [0030](decisions/0030-frame-box.md)) | the Node kept the last position; the card says Central's reason in words |
| Changed outside Photo Wall | a kept unrecorded entry (`kept-unrecorded`) | the stored values differed from the last kept change: changed at an unknown time before it |
| Kept values sent again | a sent kept entry (`sent-kept`) | Central sent the kept values anew (after Done, Copy, a display newly seen); "sent", never "shown": the Frame's answer is "Presented" |
| Earlier tries from this session | a run of not-kept rows of one tuning session | the newest shows; the earlier ones open on request |
| Restore | a Restore of a history entry into the session's draft | loads the editor; Done still keeps, Revert still puts back |
| Calibration target | the two targets read together from one phone photo, both OpenCV ChArUco boards, `contracts/calibration_target.py` ([0026](decisions/0026-calibration-targets.md), [0027](decisions/0027-calibration-targets-v2.md)) | the owner's word; Position keeps "calibration" in code only, never on a tab |
| Screen target (pre-software, post-software) | Test pattern `target-pre-software` (drawn raw) or `target-post-software` (through Photo Wall's values) | the stage's words, never "raw" or "chain"; either in any order, never "step 1" and "step 2" |
| Paper target | the printed sheet (`GET /v1/operator/calibration-target/paper.pdf`) | laid uncut under the Frame's glass with a black card behind it; never "chart" or "card" |

### Forbidden words

Outside **Details**, in any string a user reads: JSX text, string props, and the label strings domain helpers build in `.ts` files.

| Kind | Words | Checked by |
|---|---|---|
| **Bare words** (never correct in a label) | Node API, NATS, bus, hub, lease, epoch, effect gate, boot offer, qualification, Host Management, App Lifecycle, Display Host, Actuator, Activation, AssetSource, Panel, Binding, Installation, calibration, draft, on screen, Refresh, Submit | lint, with an allow list for proper names |
| **Qualified** (wrong only in one sense) | link (as a state), claimed / reported / derived (as labels), Program, Run, Player (for the box), Output, Surface, Pi (for the hardware; a kind such as Raspberry Pi 5 is right), photo app (the Player), "is visible" (as a claim about the display), OK (as a button), Error (as a heading alone) | review |

### The error template

Where the cause is stated, and nowhere else: what is wrong in plain words, naming the failing part (display, Node, Player, Central, photo library) — since when — what Photo Wall is doing about it — one button. **Details ›** holds the layer, where the evidence came from and its time. `ProblemCard` is the template as a type; a template-wide failure has no subject, a setup problem no "since".

> On Home: "Living room left: Not showing since 21:04 · Find the cause". On the page it opens, at HDMI 1: "No picture since 21:04, by the Node's clock: the Player has not reached this port. If this stays, restart the Player. See Player"

Never claim what the display lights up, and never offer a fix the system cannot perform.

### Buttons and verbs

- Verb plus object where the object is not obvious: "Restart Player", "Reboot the Node", "Show for 1 hour", "Resume schedule", "Replace with…". The ellipsis means "asks for more before acting".
- Sentence case. No "Click here", "Submit" or bare "OK".
- Pairs: Done / Revert (Live); Save / Save and apply now (Save); Change now / From the next block (Schedule); Undo (Autosave, Action); Keep / Revert (LeaveGuard).

### Units, times and numbers

| Kind | Format |
|---|---|
| Clock time | One formatter (`timeWords.js`), on the House's zone and clock ([settings catalogue](operator-console-design.md#11-settings-catalogue) #2, #5): "21:04" or "9:04 pm", no zone abbreviation. Until the shell's first read of Settings › House answers (a moment after sign-in, or while Central does not answer it), times are in the browser's zone with its abbreviation ("21:04 BST"), so a time is never shown in a zone it does not name. Acknowledgement times carry seconds ("21:04:07") |
| Since / last heard | Absolute beyond an hour ("since 21:04", "since Tue 09:12"); "3 min ago" only within the hour; always Central's receive time, never a Node's clock. A Display's state is "when last asked, 07:00": it is asked only around a power change, so a bare "On" would claim more than anyone knows |
| Check and contact times | `timeWords.js` `sinceTime`: the weekday and a 24-hour time, "Checked Sun 03:39", "Needs a look since Sun 03:39"; no zone abbreviation, no seconds; a date instead of the weekday only when a served read time says it is more than six days old. One time per page: the pool's line carries no second copy of its check's time |
| Durations | "30 s", "1 h", "1 h 30 min" |
| Lengths | House units (cm or in), one decimal at most |
| A mat's depth | Millimetres, one decimal ("2.5 mm"): a mat is a few millimetres deep, below what the house's units show (`FrameLighting`; [catalogue](operator-console-design.md) #151); a Close light's place is millimetres too |
| Light | Lux, whole with grouping ("1,234 lx"), one decimal below 10 lx ("2.5 lx"): what a light meter reads; a room light's state "On, 60 %", "Off", "Not reported yet", its last state kept with "can't tell since …" ([0028's amendment](decisions/0028-room-light.md#colour-follows-home-assistant-2026-10-25)); a colour in kelvin, whole with grouping ("3,400 K"), as stated, never rounded to the screen's table. Lux, kelvin, millimetres, degrees and percent each have one format, `src/patterns/units.ts` `unitWords` |
| Counts | Locale grouping ("41,203 photos"); exact, never "many" |
| Percent, colour | "50 %"; a colour's kelvin as in Light above; gamma "2.2" |
| Pixels | Only in Position ("nudge 10 px") and Details |

## 8. Concept → UX translation

Every journey step in the [roadmap](roadmap.md#the-journey), one row per home (page › section), exactly one template per row ("T3 + LivePreviewEditor" means the pattern inside that template). **Save** is the one place a concept's [save model](#save-models) is assigned. A step's status today and its delivery are the roadmap's.

| Step | Home | Template | Patterns | Save | Status and feedback | Empty / error |
|---|---|---|---|---|---|---|
| A1 Install Central | Setup checklist › Server | T7 | Checklist, ProblemCard | none | each step green from a real check | "Network boot files not staged" with the fix |
| A2 Sign in | Sign-in page | exception (no template) | Field, Button | Action | lands on Home | signed out, the page goes straight to the provider; no password is typed into Photo Wall ([0035](decisions/0035-operator-sign-in-through-an-identity-provider.md)): "Your account is not allowed to use Photo Wall…", "Can't reach <provider>…", "Sign-in failed. Try again." inside the card |
| A2 Owner account | Settings › People and access (`#/people-and-access`) | T8 | SettingRow (read-only), StatusChip | none (read-only); Action (Log out) | "Signed in as …"; the provider "Set by your deployment" with whether Central reaches it | token mode: "No accounts: this Photo Wall uses one shared token…" |
| A3 Connect Immich | Settings › Photo library | T8 | SettingRow, Field (the key a password field, then "Key ending …1234"), Button (Check now), ProblemCard | Save (Save checks at once) | "41,203 photos · 2,110 videos · 212 albums · 96 people" (Immich's totals, archived photos included) and the Immich user; Connected, Checking, Paste the address and key, or Needs a look; the deployment's connection reads "Set by your deployment. Change its address or key there." with Check now and no Change, Paste a new key or Remove | EmptyState "Connect your photo library: paste the address of your Immich and an API key below."; a ProblemCard per problem with its one fix, for example "Immich rejected the API key." → Paste a new key (on the deployment's connection: "Set a new API key in your deployment; Photo Wall uses it from its next start." → Check again), each saying "Photos keep playing." |
| A4 House basics | Settings › House (`#/house`; built in 2b: timezone, location, units, clock format) | T8 | SettingRow, SegmentedControl | Autosave | none | the seeded zone is Central's own and not confirmed (Night off waits until the house is saved once); when the browser's differs it is offered ("Use this browser's timezone (…)?"), never applied by itself; an unknown zone refused in plain words |
| A5 Ready for Nodes | Setup checklist › Ready for Nodes | T7 | Checklist, ProblemCard | none | "Network boot OK · release 1.4.2 ready" | the problem names the piece (DHCP, files, release) |
| B1 Node appears | Hardware › Feeds no Frame | T2 | EntityList | none | it lists itself with its own state | EmptyState "No Nodes yet", "Connect one to a display and to this network, then power it on. It appears here by itself." |
| B1 Node appears | Setup checklist › First Node | T7 | Checklist | none | done when a Node is waiting or bound | links to Hardware |
| B3 Name and place | Frame page › header › More › Rename (built in 2b) | T3 | EntityHeader, Menu, SaveDialog | Save | the header says the new name | duplicate name: "That name is taken" in the dialog, which keeps what was typed |
| B3 Name and place | Wall › Rename wall (the wall's name, #92; built in 2b) | T6 | SaveDialog | Save | the page says the new name | none |
| B3 Find a Frame on a phone | Wall, below 768 px (`WallFrames` in `domain/wall-frames.tsx`: the plan is too small to tap there, so the Frames are a list, each to its page; Edit layout keeps the plan) | T2 | StatusRows | none | each Frame's word | EmptyState "Add your first Frame" |
| B3 Name and place | Frames › wall layout (placement) | T6 | WallTile, Tabs (walls) | Autosave | overlaps flagged | EmptyState "Add your first Frame" |
| B4 Fit the picture | Frame page › Position | T3 + LivePreviewEditor | BoxEditor (its help folded under the drawing on a phone), NudgePad with a SegmentedControl **Arrows** (Move, or Size: Narrower, Wider, Shorter, Taller), SegmentedControl (step), NumberInput (Left, Top, Width, Height in pixels of the screen as it hangs), Fill the screen (the whole screen) and Centre, the Frame's two sizes as `FrameSizeFacts` ("This Frame": **Size on screen**, **Size on the wall**, the Hardware tab's words), AckBadge, LeaveGuard, then History as `PositionHistory` on `HistoryList` (each change with its time, Restore into the draft; [0025](decisions/0025-configuration-snapshots.md)) | Live (Restore only fills the draft; Done keeps) | Sent, waiting for the Frame → Presented | unbound → binding picker; Node offline → disabled with since; expired session note; no screen resolution known: the drawing stands in at the Display's own shape when it states its size, else at 16:9, and a Note says its numbers are pixels of the stand-in, kept as shares of the screen; a box cannot leave its screen, so no change is refused for that ([0030](decisions/0030-frame-box.md)); a change the live session refuses: a ProblemCard (`scope: "action"`) "Not moved" with Central's reason in words, the draft not sent again and the AckBadge "(your last change was refused)"; how the screen hangs is the Hardware tab's, named in one line with a link ("This screen hangs with its top to the right.") and marked on the drawing by the display's own top edge |
| B4 How the screen hangs | Frame page › Hardware › How the screen hangs | T3 | SegmentedControl (Upright, Top to the right, Upside down, Top to the left: `domain/turn-words.ts`), Note, LinkToOwner (to Position) | Action (applies at once; no Done) | "Sending…", then "Saved at 18:29:27. The picture turns now. Check its position on the Position tab, then press Done there." | refused: a ProblemCard "Not turned" with the words for the refusal and Central's code under Details; the Frame changed meanwhile: "Choose again" |
| B4 The Frame's facts | Frame page › Hardware › Frame | T3 | Switch (**Shows videos**: "Whether the wall plan may put videos on this Frame. Photos play either way."), `FrameSizeFacts` (FactRows, `derived`: **Size on screen**, the box's pixels and shape; **Size on the wall**, the box's share of the Display's size, width × height in centimetres, never a diagonal; owner, 2026-10-19: "diagonal inches is a weird concept when we already have width and height"), LinkToOwner ("Change its size and place on the Position tab"); no pixel, diagonal or wall-size field ([0030](decisions/0030-frame-box.md)) | Autosave (Shows videos: last write wins, no Done) | "1,920 × 1,080 pixels, 16:9" · "95 × 54 cm" | no screen size: "Not known yet: the Node has not reported this screen's resolution"; unbound: "Not known until this Frame is connected to a Node"; no Display size: "Not known (this display does not state its size)", then a muted Note "Until then, only even room light is drawn and this Frame counts as large for videos." |
| B5 Picture quality | Frame page › Overview › **Set up** and the Frame's name ([0066](decisions/0066-setup-as-a-toolbox.md)) | T3; while a tool is in use, one step alone on the tab | TaskList, ScreenSketch, MatchPad, PlacePicker, OverrideBanner (setup-hold), ProblemCard (inline) | Action: each answer is kept as it is given; **Undo** on a lamp, **Start this match again** on a match; **Stop for now** keeps what is matched | buttons wait until the Frame presents the step and the lamps state what was asked; a short tone says so; a guess is always named a guess | lamps that do not follow, a Frame that shows nothing, another setup holding the lamps, daylight while lamps are matched: each in words, with the way on |
| B5 Picture quality | Frame page › Picture | T3 + LivePreviewEditor | a FactRow **How it was set up** (Central's Found records, [0041](decisions/0041-display-setup.md)), then **Set up by eye**, a link to Overview where it lives (P1), and, with a meter sending pictures, **Measure with the meter** (`MeasuredSetup`: MeterGrid to show the grey card, StepProgress while Central measures, then Shadows and the Check on the same session); then two sections: Display (hardware), a Slider per level the display offers, read as a percent of its range with the display's own count second ("46 % (117 of 255)"; owner, 2026-10-12, picked "Percent, raw count second"), a Select of exactly its named choices per list setting, a read-only line otherwise, each with "As the display has it"; Photo Wall (software) as `PhotoWallSettings`: three Sliders (contrast 0–150 %, colour temperature, gamma), then the Display's light ([0028](decisions/0028-room-light.md)): NumberInputs for Matched light (lux) and Display black (a percent of white), sent together; then display tuning ([0024](decisions/0024-display-tuning.md)): a Test pattern (Off, White, Grey ramp, Black level, and the two screen targets of [0026](decisions/0026-calibration-targets.md) and [0027](decisions/0027-calibration-targets-v2.md), "Target: pre-software" and "Target: post-software", each line ending in the same three short sentences on printing, laying and photographing the paper target, with links to print it on Letter or A4), a Select since the targets made six choices ([§4](#4-component-and-pattern-catalogue): a SegmentedControl holds two to five), with one line under each pattern saying what to do with it ([console design §5](operator-console-design.md#5-the-frame-page); the wording lives in the tab alone), and a SegmentedControl Signal range (Auto, Full, Limited) noting that a change restarts the picture on every display of the Node; below the live editor, the Power tab's own input SettingRow (B6), saved on change outside Done and Revert ([0022](decisions/0022-picture-hardware-and-software-apart.md) R10); then History as `PictureHistory` on `HistoryList` (each change to the display's picture with its time, Restore into the editor; [0025](decisions/0025-configuration-snapshots.md)) | Live (the input row: Autosave; Restore only fills the draft, Done keeps) | the section says where a setting acts; "Checking what this display offers" until the Node has asked; Done once the Node reports the latest hardware values written, the latest software values and test pattern presented and the latest signal range answered | a write the display refuses: the row says "The display did not take it"; a set value changed on the display's buttons: "Changed on the display's buttons" with the display's value, left alone until the next change; a signal range the Node could not set: the range the display still gets |
| B5 Picture quality | Settings › Paper profiles (`#/paper-profiles`; [§4](#4-component-and-pattern-catalogue) `PaperProfiles`) | T8 | EntityList (each paper profile: name, added, used by), FileChooser (Add a paper profile), RemoveDialog (Remove, confirmed) | Action (Add, Remove) | the added paper profile on the list, named from its profile | EmptyState "Add a paper profile from your paper's maker"; a file that is not a printer paper profile, too large, or a paper profile a Frame uses: the refusal in plain words, nothing else changes |
| B4 Fit the picture | Frame page › Lighting ([§4](#4-component-and-pattern-catalogue) `FrameLighting`; [0028](decisions/0028-room-light.md)) | T3 + LivePreviewEditor | DrawnLine, Slider (mat depth), per light a FactGroup (SegmentedControl kind, Select room light, TypedNumber lux and reference, Sliders and TypedNumbers of its kind), Paper (Sliders, preset Buttons, Select profile), then History as on Position | Live, on Position's session | Sent, waiting for the Frame → Presented | no room light → LinkToOwner to House › Lights; Central's refusal in plain words |
| B5 Picture quality | House › Lights (`#/lights`; [§4](#4-component-and-pattern-catalogue) `RoomLights`; [0028](decisions/0028-room-light.md)) | T8 | EntityList (room lights; Sensors), Dialog (add, change; Remove, confirmed), Note (where a Sensor belongs), LinkToOwner (the Nodes) | Action (Add, Change, Remove) | each light's state now and when it was last heard, read every 3 s | EmptyState per list; a refusal (a light a Frame uses, a Sensor that measures a light, a reference already taken) in plain words in its dialog, nothing else changes |
| B5 Picture quality | Settings › Home Assistant (`#/home-assistant`; [§4](#4-component-and-pattern-catalogue) `HomeAssistant`) | T8 | FactRow (the link), EntityList (entities; messages not recorded), Dialog (Link) | Action (Link) | the link's state since when; each entity's last word, read every 3 s | EmptyState per list; a reference already taken: the refusal in plain words in the dialog |
| B6 Power | Frame page › Power | T3 | SettingRow, Button (Test), Note (live status, in place of `AckBadge`, whose words are the live editor's), LinkToOwner | Autosave (options), no Undo until `UndoToast` exists; Action (Test) | "Waiting for the Frame" until the Node answers the change that carried the test, then "Display confirmed off" / "Display confirmed on" / "Picture stopped; the display may sleep" / "Display didn't answer" / "Left on: the display is showing another input", or for an external controller "Home Assistant says its switch is off" / "Home Assistant did not turn its switch off" ([0065](decisions/0065-a-display-home-assistant-switches.md)); the Frame can't be reached: `FrameNotReached` over the tab | no method answered (`not-supported`): EmptyState naming the External controller; unbound: "Choose which Node and HDMI port feeds this Frame", linking to Hardware |
| B7 First photos | Setup checklist › First photos | T7 | Checklist, MediaGrid | none | done when a Frame is Showing | Immich not connected → that step first |
| C1 Wall layout | Frames › wall layout | T6 | WallTile, Field (size in house units) | Autosave | overlaps flagged | EmptyState "Add your first Frame" |
| C2 Rooms and groups | Frames › Groups | T2 | EntityList, TargetPicker | Autosave | member count | rooms make groups by themselves |
| C3 Copy settings | Frame page › Picture | T3 + QuickActionSheet | TargetPicker, AckBadge per Frame | Action + Undo | per Frame: requested → acknowledged | a display that refuses a value: that Frame's row says so |
| C4 Two displays per Node | Frame page › Hardware | T3 | SettingRow, LinkToOwner (as built: the Node's page has a section per HDMI port, `PortLayer`, read-only for the connection, and links a free port to the Wall), `DisconnectDialog` | Autosave; Disconnect is a plain confirm, not Undo: what it loses cannot be put back by connecting again (the Frame goes dark at once and its Scenes are planned again without it, so what they showed on it does not resume), and an Undo would race the new plan | "Fed by Node 3f2a9c, HDMI 2" | port in use: the picker shows by which Frame |
| C5 Span | Frames › wall layout | T6 | WallTile | Autosave | deferred ([roadmap](roadmap.md#deferred-and-what-that-costs)) | none |
| D1 Pick photos | Photo source editor › Include | T4 (`EditorPage`) | IncludeExcludePicker, MultiToggle, MediaGrid, SaveBar, Sheet | Save | live count and thumbnails at each photo's ratio | "No photos match all of these: …" naming every choice the query makes, each with a Clear (per-choice counts are not built: each would be one more Immich search) |
| D2 Exclude | Photo source editor › Exclude | T4 | IncludeExcludePicker, SettingRow | Save | the pool beside the form is read again from the top | Leave out albums, people and tags (none by default) and Leave out screenshots (on by default); one fixed line, not a switch: "Archived, hidden and locked photos are never included." |
| D3 Photo fit | Scene editor › Photo fit (the flow's Playback step; the flow runs Kind → Frames → Photos → Playback → Review since follow-ups C1) | T4 | SettingRow, Slider (Crop limit, whole percent, its range from Settings › Photo fit; unset follows the house crop limit and says so, Reset follows it again; help: "The most of a photo a Frame may cut away to fill itself. Faces and the interesting part are always kept."), each step previewing its own question from one read: Frames, each Frame a `FrameFitTile` beside its checkbox, its count once the Scene has photos; Photos, the Source cards, then right under them FitBoard led by the wall (the Scene's Frames side by side, each with a different photo; a strip below `md`), then one line of the chosen Sources' actions (Check now, Remove, Manage in Sources; the cards say each check's state); Playback, FitBoard led by the crop limit right under its slider (the shapes each Frame takes, then each Frame's count, its drag answered by shape before it is let go); a strip on Review, its sheet with "Raise the crop limit to N %") | Save | the board | a Frame nothing fits: said once, where it is drawn: "Most of these photos are 3:2 and hall's Frame output is 9:16: add photos closer to 9:16 or raise the crop limit." (before hall reports its output: "hall is planned at 9:16") |
| D3 Photo fit | Frame page › Overview › Photos | T3 | one row per Scene showing photos here: how it relates to now ("Playing now", "Scheduled …", "Not scheduled"), LinkToOwner to the Scene, what this Frame gets from it (FitBoard led by the Frame: its tile and the photos it would show, then its counts, not naming the Frame again; its Frame output in pixels under Details; a small tile of its own below `md`); the Position editor a line judged with the unsaved box ("Judged at its Frame output as you set it, 16:9"); a Frame whose screen size is not known, one line: "Its screen size is not known yet, so no photo is judged for it.", its pixels under the Details of the board it opens | none (read-only) | the board | "No Scene shows photos from a Source on this Frame yet" with "Put content on this Frame" |
| D3 Photo fit | Settings › Photo fit (`#/photo-fit`) | T8 | SettingRow (house) per tuning value, its range Central's (`FitSettingsView.ranges`): Crop limit, Space kept around a face, Smallest face that counts; under Advanced the rest, Crop positions tried under its Details; a compact FitBoard judged with the values as typed | Save ("Each Frame uses it from its next photo; the photos showing now finish their turn.") | the board | a value outside its range: its field's error |
| D4 Order | Scene editor › Order (the flow's Playback step) | T4 | SettingRow, SegmentedControl (Order: Shuffle, Oldest first, Newest first, On this day), NumberInput (Don't repeat within, days; 0 reads "Off"; help: "A photo shown recently waits its turn, but a Frame never goes blank because of it.") | Save | Review lists both | none |
| D5 Timing and transitions | Scene editor › Timing | T4 | SettingRow, Slider | Save | preview plays the timing | none |
| D5 The Node's everyday photos (#162, #163; [0063](decisions/0063-a-pi-keeps-a-show-of-its-own.md)) | Hardware › the Node's page › Everyday photos | T3 | SettingRow, Select, FactRow | Autosave | how the Node gets on, by its own word | no source saved: "Add one on Sources"; the photo library away or refusing: what it keeps showing; an older version: "Not reported" |
| D6 What comes next (#164; [0067](decisions/0067-a-node-plays-its-own-queue.md)) | Frame page › Overview › Up next | T3 | RecordRows, Menu, Sheet, MediaGrid, SaveDialog, OverrideBanner, UndoToast | Action | each change is asked of the Node and the list is read again: what it shows is the Node's answer; a Show now says it is getting ready until it takes the Frame | the Node does not answer: it goes on by itself, its list not known here; a photo that can't be shown says why in its row; the photo library away: "goes round the photos it has" |
| D6 Video: pace ([0054](decisions/0054-pace.md)) | Scene editor › When Frames move on (the flow's Playback step) | T4 | SettingRow, SegmentedControl (When Frames move on: In step, Each on its own, One video leads; then Which video leads: The longest, The shortest; then, for the longest, When a video ends early: Hold the last picture, Show the first picture, Loop), each asked only where it means something, its help saying what the choice does | Save | Review says it in one row | none |
| D6 Video | Scene editor › Video | T4 | SettingRow, Slider, Switch | Save | share also shown as a count | no videos match: one-line note |
| D7 Captions | Scene editor › Captions | T4 | SettingRow, SegmentedControl | Save | preview shows a caption | none |
| E1 Weekly routine | Schedule › week page (`#/schedule`), content lanes; the Schedule flow's When step | T5 | WeekCalendar, Sheet, SaveBar | Save (from the next window; **Save and apply now** on a playing Schedule) | now line; block labels; Review lists Central's next windows; "ends next day" shown when the end is at or before the start | only the Default Scene band + "Add a Schedule"; a newer save: reload |
| E2 Night off | Schedule › week page › Power lane › Rules | T5 | WeekCalendar, PowerLane, NightOffEditor | Save (a stale save reloads) | grey band "Off 23:00 – 07:00" | a Frame with no power method: "black screen only" |
| E3 Sunrise and sunset | Schedule › editor (When step) and Power lane › Rules | T5 | SettingRow, Field, NightOffEditor | Save, as E1 and E2 | resolved time beside the rule ("sunset −30 min · 18:42") | no House location → choices disabled, "Set the house location" linking to Settings › House |
| E4 Holidays | Schedule › editor › Date range | T5 | Field, TimelineLane | Schedule | the range overrides blocks visibly | overlaps explained by priority |
| E5 Default content | Schedule › week page › Default Scene | T5 | SettingRow, Select | Action (applies at once; "Nothing" allowed) | the band fills the gaps | none chosen → `todo` chip |
| E6 Why is this playing? | Frame page › Overview (built in 2b; the Power tab reads the same power line; Home tiles in 3b-i) | T3 | FrameWhy, LinkToOwner | none | one sentence: "Evenings is playing; it beat the Default Scene (lower priority)", and the power line "Resting: Night off until 07:00" | "Not heard from the Node"; a display that did not answer is a power problem, never Resting |
| F1 Glance | Home › map (built in 3b-ii) | T1 | WallMap, WallTile, FrameTile, PresentedPicture, HealthBadge | none | pushed; the Frame's word, what plays, and a picture of what its Node says it presents, changed only when the Node states the next ([0039](decisions/0039-the-live-map.md)) | per-tile Can't tell with no photo (a dashed shape); nothing presented: a solid shape; "Photo not available" in the Frame's shape; the last photo faded while Home's read is not current; house banner if Central unreachable |
| F1 Glance (#106) | Frame page › header (built in 3b-ii) | T3 | EntityHeader `picture`, FrameTile, PresentedPicture | none (shown, never set) | the same picture, 96 px high, with "Presented since 21:04" | "Nothing presented"; Can't tell: a dashed shape; "Photo not available" |
| F2 Skip and previous | Home › tile (built in 3b-i, slice 3) | T1 | WallTile `menu` and `ask` (`FrameAskSlot`), AckBadge | Action | "Sent, waiting for the Frame" → "Presented · 21:04" when the Frame shows the next photo | absent, never disabled, when Central does not offer it (`FramePlace.can`): a photo placed by hand, nothing playing, Resting ([design §12](operator-console-design.md#12-where-a-power-users-expectation-meets-a-written-requirement)) |
| F2 Skip and previous | Frame page › header (built in 3b-i, slice 3) | T3 | Button (Skip is the primary), AckBadge | Action | as on Home | as above |
| F3 Never show | Home › tile, Frame page › header's More (built in 3b-i, slice 3) | T1 | WallTile `menu`, UndoToast above the bottom tabs | Action + Undo | "Hall: this photo won't show again. · Undo" | a photo placed by hand: "it stays until the Scene ends" in the toast |
| F3 Never show | Show › Never show list (`#/never-show`, built in 3b-i, slice 3) | T2 | MediaCard (one photo drawn whole), UndoToast | Action + Undo | **Show again** per photo; "Added Tue 21:04 by …" | EmptyState "No photo is on the Never show list."; a photo the library no longer has: "Deleted in Immich" |
| F4 Show now | Home › Show now (and the phone tab), "Show now here…" in a Frame's menu | T1 + the Show now flow | TargetPicker, OverrideBanner (takeover, from live data in 3b-i, slice 3) | Action | banner "Showing “Garden” — by Matt until 22:04" with its Frames and **Back to normal** (natural completion: the banner goes when the Run has ended) | nothing matches: error inside the flow |
| F5 All off/on | Home › quick actions | T1 | Button, UndoToast | Action + Undo | per Frame acknowledged; displays that didn't answer listed by name | none |
| F5 All off/on | Schedule › week page header (All off, All on, A hold lasts) and Power lane (the hold; built in 2a) | T5 | Button, PowerLane, WeekCalendar | Action (Resume schedule) | hatched hold with who and until; a held page shows "Held off until 07:00" | none |
| F6 Phone layout | AppShell | exception (no template) | BottomTabs, cards, Sheet, Menu (as a sheet) | n/a | bottom tabs Home · Show now · Schedule · More below the switch (built in 3b-i); More opens the menu | no sideways scrolling anywhere (checked on every page, [§9](#9-enforcement)) |
| F7 Home Assistant | Settings › Integrations | T8 | SettingRow, Checklist (live checks), Button (Test), ConfirmDangerous (Remove) | Autosave; Action (Test, Remove) | "Broker connected → Home Assistant online → 12 devices published → last command 21:04" | "Broker rejected the username/password" |
| F8 Pause | Home › tile (default length #86), the Paused banner (built in 3b-i, slice 3) | T1 | WallTile `menu`, OverrideBanner (pause) | Action (its way back: **Carry on**) | the Frame reads Showing; "Paused until 22:04"; the banner "Paused — by Matt until 22:04" ([§6](#6-status-and-severity); 0036, finding F3); under Night off the word is Resting and the banner says "· the display is off for Night off" | no answer within a minute: ProblemCard inline, **Try again** |
| F8 Pause | Frame page › header (built in 3b-i, slice 3) | T3 | Button (Pause for 1 hour, or Carry on), the header's `Note` "Paused until 22:04" | Action | as on Home | as above |
| G1 Health at a glance | Home › house word, and the top bar on every page (built in 3b-i) | T1 | HouseWord, HomeBoard, StatusChip | none | the house word and its counts ("All good", "6 Frames showing, 2 resting"), from Central ([§6](#6-status-and-severity)) | Can't tell rather than a guess; Central did not answer: one Can't tell card |
| G1 Hardware at a glance | Hardware list, and its menu entry (built) | T2 | `LayerStatus` (Central), EntityList | none | "1 needs you", and a chip per thing to know on each row | Can't tell since when Central stopped answering |
| G2 Diagnose | Home › Frames that need a look, and the Frame page's header (built; [0038](decisions/0038-the-node-api-and-what-each-view-shows.md#as-built-the-last-part)) | T1; T3 | StatusRows, EntityHeader, FindTheCause; ProblemCard for a house trouble | none | "<Frame> · <Word> since <time> · Find the cause" | "cause not known" in the link's place; a house trouble is one card with one link |
| G2 Diagnose | Where Find the cause lands: the Node's page at the part at fault, Hardware (Central), the Scene's Photos step, Settings › Photo library, House › Lights (built) | T3; T2; T4; T8 | LayerStatus, ProblemCard | the fix's own | the cause by name, since when, what to do; the part landed on takes the focus | the place says when it cannot tell |
| G2 Diagnose | Frame page › Overview (not built: Central serves the recent changes, the page does not read them yet) | T3 | ProblemCard, Disclosure, FactRow | none | recent problems with times | none |
| G3 Restart | The Node's page › Player (Restart Player, with or without Frames) and Node (Reboot the Node); nowhere else (built) | T3 | StepProgress, Dialog (Reboot's confirm), ProblemCard | Action | Restart Player: "Asked → Stopped → Starting up → Running"; Reboot the Node: "Asked → Accepted → Online again" | a failed step with its time and Retry; Restart Player is asked once and never repeated |
| G4 Replace a Node | Frame page › Hardware › Replace with… | T3 + QuickActionSheet | Select (the waiting Node), UndoToast | Action + Undo | "Living room left is now fed by pw-91c0" | no waiting Node: "Plug in the new Node" |
| G4 Replace a Node | Nodes › New Nodes waiting | T2 | EntityList, QuickActionSheet ("Which Frame did you plug this into?") | Action + Undo | one tap binds | EmptyState as in B1 |
| G5 Display changed | Frame page › Hardware (prompt) | T3 | ProblemCard (`todo`) with one step, FactRow | **Re-check Position** links to Position ("Check where the picture sits on the new display, then press Done."); the new display's mode and size reshape the Frame by themselves ([0030](decisions/0030-frame-box.md)) | Frame not ready until Position is re-checked | a display with no usable serial: "Recognised by make and model on this Frame" ([design §6](operator-console-design.md#6-display-identity)) |
| G5 Display changed | Frame page › Position (re-check) | T3 + LivePreviewEditor | as B4 | Live | Done clears the block | as B4 |
| G6 Updates | Settings › Updates | T8 | SettingRow, StepProgress, ConfirmDangerous | Autosave (choice); Action (Apply) | "1.5.0 downloaded · Apply", then per-Node progress | download failed: error template |
| G7 Backup and restore | Settings › Backups | T8 | SettingRow, EntityList, ConfirmDangerous (with preview) | Autosave; Action (Restore, confirmed) | "Last backup 03:00 · 2.1 MB" | EmptyState with "Back up now" |
| G8 Logs | The Node's page › Logs | T3 | LogView, SettingRow (log level) | Autosave | following, pushed | Node offline: last lines kept, Can't tell since |
| G9 Notifications | Settings › Notifications | T8 | SettingRow, Button (Send a test) | Autosave; Action (test) | "Last sent Tue 21:04" on the channel's chip | EmptyState "Choose where to be told"; a channel that refused: its chip Not sent, with why |
| G10 Retire and reset | The Node's page (danger zone: Retire, as built for a Node that feeds no Frame; one that feeds a Frame offers Disconnect every Frame instead) | T3 | Section "Danger zone", `RetireDialog` (`SaveDialog danger`, type its name) | Action (confirmed) | "Mantel Pi is retired." (it feeds no Frame by then) | Central's refusal in words ("This Node still feeds a Frame. Disconnect every Frame first.") |
| G10 Retire and reset | Settings › Backups (danger zone: Reset Central) | T8 | Section (danger), ConfirmDangerous (type to confirm, with a backup offered first) | Action (confirmed) | the console returns to the Setup checklist | none |
| G11 Upgrade Central | Settings › Updates (Central's version, read-only) | T8 | HealthBadge, LinkToOwner (to the backup taken before it) | none | "Central 1.6.0 · backup taken 03:00 before the upgrade" | upgrade held because the backup failed: error template |

G10's Reset Central and G11's version line have no home in the [settings catalogue](operator-console-design.md#11-settings-catalogue) or the design's pages yet; the homes above are this document's proposals until the design adds them.

## 9. Enforcement

Strongest guarantee first. "Enforced" holds on the branch today; "Add" is proposed.

| Rule | Guarantee | Status |
|---|---|---|
| Layers import down; the catalogue imports no console model; a domain context's folder imports no other context's, with no allow-list (S1) | test (`tests/test_console_routes_r4.py`) | enforced |
| Central's types, limits, patterns, constants and refusal codes are generated, never retyped | **compile + test:** `src/generated/contract.ts` from `central/console_contract.py` (`python -m scripts.console_types`; `tests/test_console_types.py` runs `--check`) | enforced |
| Every refusal code has words | **compile:** a `Record<…Refusal, string>` over the generated union per context | enforced |
| The light contexts type no limit | **lint:** `no-magic-numbers` and JSX number props in `src/domain/room-lights` and `src/domain/frame-lighting` (0, 1 and -1 only) | enforced |
| Pages and domain components do not style (S2) | lint | enforced |
| Colour only from semantic tokens (S3) | lint (+ palette cleared) | enforced |
| Every story renders, passes axe and matches its baseline in dark and light | test (`tests/browser/test_console_catalog_browser.py`) | enforced |
| Catalogue and pages type-check | compile (`npm run typecheck`) | enforced |
| Six words ↔ severity, their order, the house word (P6) | **compile:** exhaustive `Record<StatusWord, Severity>` and the branded status verdict in `src/domain` ([§6](#6-status-and-severity)) | add |
| Done only after the Node acknowledges (P3) | **compile:** `LivePreviewEditor` derives Done from `ack` and `latestRevision` | add |
| The error template has its parts | **compile:** `ProblemCard` requires `verdict`, `what`, `doing`, `action` (except a refused request), and for `scope: "live"` (a Frame or Node problem) also `subject` and `since` | add |
| Equipment settings say where they act (P2) | **compile:** `SettingRow`'s discriminated union; `actsOn` a closed union, required for `kind: "equipment"` | add |
| Templates render every state | **compile:** templates take `LoadState<T>`; **test:** each template's stories include `Loading`, `Empty`, `Error`, `CantTell` | add |
| Every page is a template (P7) | **lint:** a custom rule that a `src/pages` file's default export renders a `patterns/templates/*` component at its root; the two listed exceptions carry an inline disable naming §3 | add |
| Accent only for actions (P6) | **lint:** `better-tailwindcss/no-restricted-classes` refusing `(text\|bg\|border\|ring\|outline)-accent*` except in an allow list of primitives (`ui/button`, `ui/disclosure`, `ui/link`, `ui/tabs`, `ui/segmented-control`, `ui/slider`, `ui/switch`, and `patterns/box-editor` for its draggable handles). `entity-header.tsx:23,31` must move to those primitives first | add |
| Plain words (P5) | **lint:** a rule over JSX text, string props and string literals in `src/domain` and `src/pages` (including `.ts` helpers that build labels) refusing the bare [forbidden words](#forbidden-words), read from one list file, which then becomes the list's home and §7 links to it; qualified words stay review | add |
| Type sizes only from roles | **lint:** clear Tailwind's size scale in `tokens.css` and define five role tokens, so `no-unknown-classes` refuses `text-sm`. Cost: the 25 size classes in `ui` and `patterns` are renamed in one sweep (no visual change if each role keeps today's value). Alternative: keep the scale and rely on S2 (sizes already appear only in `ui` and `patterns`), review-only | add (recommended at the DS sweep) |
| Icons only through `ui/icon` | **lint:** `no-restricted-imports` of the icon package outside `src/ui` | add at 3b-i |
| Every pattern has stories | **test:** every `src/patterns/**/*.tsx` has a `.stories.tsx` | add |
| Phone layout holds (F6): every page of a lived-in house at 390 px never scrolls sideways, each control is a 44 px target, and axe finds nothing (headings that skip no level and a button's words in its accessible name included) | test (`tests/browser/test_console_phone_rules_browser.py`, over the pages listed once in `lived_in_house.py` `routes`) | enforced |
| A pattern looks right on a phone | **test:** a story with a phone viewport where the pattern changes shape there | enforced where the story exists |
| Every roadmap step has a translation row | **test:** `scripts/check_docs.py` checks each step id in the roadmap tables appears in [§8](#8-concept--ux-translation) | add |
| One home per setting (P1), one concern per tab, qualified words, one primary per view | **review:** the console-ux skill's checklist | review |
| A UI PR shows its change | **review:** every PR that changes the console embeds before and after screenshots in dark and light in its description | review |

Costs: the compile-time members constrain props (a page cannot pass free text as a Frame status); the forbidden-words lint needs an allow list for proper names; the phone screenshots cost CI time.
