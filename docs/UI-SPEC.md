[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — UI-SPEC

> Implementation-level UI contract. `DESIGN.md` = principles, tokens, screen map. This file = routes, component props, states, API bindings, copy, a11y, and UI acceptance tests.

## Stack and Conventions
- **Framework:** Next.js (App Router) + TypeScript (strict) + Tailwind; components in `web/components/`.
- **Data:** `fetch` wrapper in `web/lib/api.ts`; types mirror `api/schemas.py`; no business logic in the UI.
- **State:** React state + `useReducer` for the chat machine; server state via SWR (eval, traces).
- **Auth (demo):** tenant switcher sets `X-Tenant` / demo token; role shown in header; server is the authority.
- **Theming:** CSS variables from `DESIGN.md` tokens; light/dark.

## Routes
| Route | Screen | Roles |
|---|---|---|
| `/` | Chat | community, maintainer |
| `/drafts/[id]` | Draft review + approval | maintainer |
| `/traces/[traceId]` | Trace viewer | owner of request, maintainer |
| `/eval` | Eval dashboard | all (read-only) |
| `/about` | Limitations + how it works | all |

## API Types (UI-side)
```ts
type Citation = { n: number; chunkId: string; title: string; url: string;
  sourceType: "doc"|"issue"|"discussion"|"code_doc"|"triage_note";
  state?: "open"|"closed"; aclLevel: "public"|"maintainer"; excerpt: string; score: number };

type AskResponse =
  | { kind: "answer"; traceId: string; text: string; citations: Citation[]; similar: Citation[]; confidence: "high"|"medium"|"low" }
  | { kind: "clarify"; traceId: string; question: string; options?: string[] }
  | { kind: "refuse"; traceId: string; reason: string; nearest: Citation[] };

type Draft = { id: string; status: "pending"|"approved"|"rejected"|"executed"|"failed";
  body: string; citations: Citation[]; target: { repo: string; kind: "comment"; issue?: number };
  payloadHash: string; resultUrl?: string };

type EvalRow = { config: "A"|"B"|"C"|"D"|"E"; metrics: Record<string,{ value:number; lo:number; hi:number }>; n: number };
```
- **Endpoints:** `POST /v1/ask`, `POST /v1/drafts`, `POST /v1/approvals/{id}`, `POST /v1/feedback`, `GET /v1/traces/{id}`, `GET /v1/eval/runs`.

## Global Layout
```text
┌──────────────────────────────────────────────────────────┐
│ Logo  Chat  Eval  About        [Tenant ▾][Role badge][☾] │  Header (sticky)
├──────────────────────────────────────────────────────────┤
│ ApprovalBanner (only if pending writes)                  │
├───────────────────────────────┬──────────────────────────┤
│ MessageList                   │ CitationDrawer (desktop) │
│  UserBubble / AnswerCard ...  │  chunk text, URL, meta   │
├───────────────────────────────┴──────────────────────────┤
│ SourceChips [Docs][Issues][Both]   [ input .......... ➤ ]│
└──────────────────────────────────────────────────────────┘
```
- **≥1024px:** two columns, drawer docked right (360px).
- **<1024px:** drawer becomes a bottom sheet; header collapses tenant + role into a menu.
- **<640px:** source chips scroll horizontally; input stays sticky above the safe area.

## Chat State Machine
```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Sending: submit
    Sending --> Answer: kind=answer
    Sending --> Clarify: kind=clarify
    Sending --> Refuse: kind=refuse
    Sending --> Error: network or 5xx
    Error --> Sending: retry
    Clarify --> Sending: reply
    Answer --> Idle
    Refuse --> Idle
    Answer --> DraftRequested: maintainer clicks Draft reply
    DraftRequested --> Idle: navigate to draft
```
- **One request in flight;** the input is disabled while `Sending`, Esc cancels via `AbortController`.

## Components

### MessageList
- **Props:** `messages: Message[]`, `onOpenCitation(c)`, `onFeedback(id, v)`.
- **Behavior:** auto-scroll to newest unless the user scrolled up; `aria-live="polite"` on the newest message.

### Composer
- **Props:** `disabled`, `onSubmit(text, sources)`.
- **Rules:** Enter sends, Shift+Enter newline; max 2,000 chars with counter at 1,800; trims whitespace; empty is disabled.
- **SourceChips:** multi-select, default "Both"; maps to `filters.source_type`.

### AnswerCard
- **Props:** `text`, `citations`, `similar`, `confidence`, `traceId`.
- **Rendering:** markdown (code blocks with copy button); `[n]` markers become `CitationMarker` buttons.
- **Footer:** 👍 / 👎 (+ optional correction text), "View trace", and for maintainers "Draft reply".
- **Confidence chip:** high = neutral, medium = amber, low = amber + "Verify sources" text (never color alone).
- **Similar issues:** collapsible list of `SourceChip`s with state badge.

### RefusalCard
- **Content:** headline "I can't answer that from the available sources."
- **Shows:** `reason`, up to 3 `nearest` sources, "Rephrase" button that refocuses the composer.
- **Never** presents a guess as an answer.

### ClarifyCard
- **Content:** one question; optional quick-reply chips; typing a reply also works.

### CitationMarker / SourceChip / CitationDrawer
- **CitationMarker:** `[n]` button; hover = tooltip with title + 140-char excerpt; click opens drawer; `aria-label="Open source n: {title}"`.
- **SourceChip:** type icon, title (truncate 48 chars), state badge (Open/Closed), lock icon if `aclLevel=maintainer`.
- **CitationDrawer:** full excerpt (highlighted match), link "Open on GitHub/docs" (`rel="noopener noreferrer"`), metadata (path/issue #, labels, dates, score); `Esc` closes; focus returns to the trigger.

### TenantSwitcher
- **Options:** `community`, `maintainer`; switching clears the conversation and shows a toast "Switched to {tenant}. Conversation cleared."
- **Role badge:** always visible; maintainer-only content never rendered for community.

### ApprovalBanner
- **Visible when:** ≥1 draft is `pending`; text "N draft(s) awaiting approval" + link.
- **Style:** high-contrast, non-dismissible while pending.

### DraftReview (`/drafts/[id]`)
- **Layout:** left = editable draft (textarea, markdown preview toggle); right = citations used.
- **Target panel:** repo name (sandbox label), issue/comment type, **exact payload preview**.
- **Actions:** `Approve & post to sandbox` (primary), `Reject`, `Save edits`.
- **Rule:** editing after approval is impossible; editing before approval changes `payloadHash`.

### ApprovalModal
- **Trigger:** clicking Approve.
- **Shows:** target repo, final payload, "This will create a real comment in the sandbox repo."
- **Controls:** `Confirm` (focused last), `Cancel` (default focus); Confirm disabled for 1s to prevent accidental double-click.
- **Result states:** posting → success (link to comment) | failed (reason, retry, no duplicate post).

### EvalDashboard (`/eval`)
- **MetricTable:** rows = configs A–E, columns = metrics; cell = `value [lo, hi]`.
- **Delta highlight:** shown only when paired-delta CI excludes 0 (server-provided flag); otherwise neutral "n.s.".
- **Panels:** retrieval metrics, answer metrics, security (leak count, ASR before/after), latency/cost, judge agreement, run metadata (corpus manifest, model IDs, git SHA, n).
- **Chart:** CI error bars per config for Recall@5 (simple SVG/Recharts); table is the source of truth, chart is secondary.
- **Empty state:** "No eval runs yet. Run `make ablate`."

### TraceViewer (`/traces/[traceId]`)
- **Timeline:** spans (plan, retrieve, rerank, sufficiency, generate, tool) with duration, provider, tokens, cache hit.
- **Expandable:** retrieved chunks with scores and ACL level; tool calls with args (redacted).
- **Access:** 403 page if the user's role cannot see the trace.

## State Matrix
| Screen | Loading | Empty | Success | Error |
|---|---|---|---|---|
| Chat | typing indicator + disabled composer | starter prompts (3 examples) | AnswerCard | inline error + Retry + trace ID |
| Drafts | skeleton | "Draft not found" | editable draft | banner with reason |
| Eval | table skeleton | "No eval runs yet" | table + chart | "Couldn't load results" + Retry |
| Trace | skeleton timeline | "Trace expired" | timeline | 403 / 404 pages |

## Starter Prompts (empty chat)
- "Why does returning a Pydantic model fail response validation?"
- "Find issues similar to: dependency with yield not closing."
- "How do I run background tasks after returning a response?"
- *(verify each returns a sensible result before shipping; replace if not)*

## Copy Deck
| Context | Text |
|---|---|
| Refusal headline | I can't answer that from the available sources. |
| Refusal body | The closest sources are below, or try rephrasing with more detail. |
| Low confidence | Low confidence — verify the sources before relying on this. |
| Router exhausted | Model providers are busy. Please retry. (Trace: {id}) |
| Approval modal | This will create a real comment in the sandbox repo. |
| Tenant switch | Switched to {tenant}. Conversation cleared. |
| Rate limited | You're sending requests too quickly. Try again in {n}s. |
- **Tone:** plain, no apologies spiral, no claims of certainty.

## Accessibility
- **Contrast:** WCAG AA for text and UI controls, both themes.
- **Keyboard:** all actions reachable; visible focus ring; modal traps focus and restores it on close.
- **Screen readers:** `aria-live` for new messages, `role="dialog"` + `aria-modal` for modal and drawer, citation buttons labeled, table has `<caption>` and header scopes.
- **Not color alone:** badges include text/icon; confidence and state are textual.
- **Motion:** respects `prefers-reduced-motion`; no auto-playing animation.

## Security in the UI
- **Render untrusted text safely:** markdown sanitized (no raw HTML, no `javascript:` URLs); external links `rel="noopener noreferrer"`.
- **No secrets client-side:** only the demo token; sandbox GitHub token never leaves the server.
- **Maintainer-only content:** never cached client-side across tenant switches; clear state on switch.
- **CSP:** default-src self; connect-src API origin only.

## Performance Budgets
| Item | Budget |
|---|---|
| First contentful paint (local/prod build) | < 1.5s |
| JS for `/` route | < 200 KB gzipped |
| Input latency while typing | no dropped frames; message list virtualized beyond 100 items |
| Eval page | server-rendered table; chart lazy-loaded |

## UI Acceptance Tests (Playwright)
- **Answer path:** ask a seeded question → AnswerCard with ≥1 citation → click `[1]` → drawer shows matching chunk.
- **Refusal path:** ask an unanswerable question → RefusalCard with nearest sources, no `[n]` markers.
- **Tenant isolation:** as `community`, query for a maintainer-only topic → no lock-icon sources visible; switch to `maintainer` → visible.
- **Approval:** request draft → Approve → modal → Confirm → success link; Cancel path posts nothing; double-click Confirm posts once.
- **Error:** simulate 503 → error state + Retry works.
- **Keyboard:** complete the answer path without a mouse; modal focus trap verified.
- **A11y:** axe scan on `/`, `/eval`, `/drafts/[id]` has zero serious/critical violations.
- **Responsive:** snapshot at 375px, 768px, 1280px.

## Build Order (UI)
1. Chat + Composer + AnswerCard + CitationDrawer (Phase 1).
2. RefusalCard + ClarifyCard + SourceChips (Phase 2).
3. DraftReview + ApprovalModal + ApprovalBanner + TraceViewer (Phase 3).
4. TenantSwitcher polish + security rendering rules (Phase 4).
5. EvalDashboard + About + a11y/responsive pass (Phase 5).
