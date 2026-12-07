[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — DESIGN (UI/UX)

> Implementation details (routes, props, states, API types, UI tests) live in `UI-SPEC.md`.

## Principles
- **Evidence first:** citations are visible, clickable, and never decorative.
- **Refusal is polite and useful:** show why, plus nearest sources.
- **Approval is unmissable:** write actions are a distinct, deliberate step.
- **Minimal:** one primary screen, one secondary (eval), no settings maze.

## Screen Map
```mermaid
flowchart TD
    H["Header: tenant switcher + role badge"] --> CH["Chat"]
    H --> EV["Eval dashboard"]
    H --> TR["Trace viewer"]
    CH --> CIT["Citation drawer"]
    CH --> DR["Draft review"]
    DR --> AP["Approval modal"]
    CH --> TR
```

## Screens
| Screen | Contents | Key states |
|---|---|---|
| Chat | message list, input, source filter chips (Docs / Issues / Both) | empty, loading, answer, refusal, clarify, error |
| Citation drawer | chunk text, source URL, state/labels, score | open, closed |
| Draft review | editable draft, citations, "Approve & post to sandbox", "Reject" | pending, approved, rejected, failed |
| Approval modal | target repo, exact payload, role, confirm button | confirm, cancel |
| Eval dashboard | ablation table, CI bars, judge agreement, latency/cost | loading, empty, loaded |
| Trace viewer | timeline of spans, retrieved chunks, tool calls | collapsed, expanded |

## Components
- **AnswerCard:** answer text with inline `[1]` markers, source list, confidence/uncertainty chip, feedback buttons.
- **RefusalCard:** reason, "closest sources" list, rephrase suggestions.
- **ClarifyCard:** one question, quick-reply chips.
- **SourceChip:** icon by type (doc/issue/discussion), title, state badge.
- **TenantBadge:** shows `community` or `maintainer`; maintainer-only chunks get a lock icon.
- **ApprovalBanner:** persistent, high-contrast, shows pending write count.
- **MetricTable:** value ± CI, delta vs previous config highlighted only when CI clears 0.

## Interaction Rules
- **Citations:** hover previews chunk; click opens drawer; broken citation impossible by validation.
- **Streaming:** optional; if on, citations resolve at completion.
- **Errors:** router exhaustion shows "model providers busy, retry" with trace ID.
- **Keyboard:** Enter sends, Shift+Enter newline, Esc closes drawers.
- **Accessibility:** contrast AA, focus rings, ARIA labels on citations, no color-only status.

## Visual Tokens
| Token | Value |
|---|---|
| Font | system sans; mono for code and IDs |
| Primary | teal `#0F766E` |
| Danger / refusal | amber `#B45309`; error `#B91C1C` |
| Surface | light `#FFFFFF` / dark `#0B1220` |
| Radius | 8px cards, 999px chips |
| Spacing scale | 4, 8, 12, 16, 24, 32 |
- **Dark mode:** supported via CSS variables; code blocks always monospaced with horizontal scroll.

## Demo Script (for README video)
1. Ask an answerable docs question → cited answer.
2. Ask a similar-issue question → issues surfaced.
3. Ask an unanswerable question → refusal with nearest sources.
4. Switch to `community`, query for maintainer notes → not visible.
5. Maintainer requests a draft → approve → sandbox comment link.
6. Open eval dashboard → ablation table.
