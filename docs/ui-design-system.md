# UI design system

React, Tailwind CSS and Lucide icons in `frontend/`. Shared pieces are in `frontend/src/ui.tsx`.

| Token | Use |
|---|---|
| Inter, 16px body | All text |
| Slate | Page, text and borders |
| Emerald `#059669`, with 700 for buttons and small text | GO, passed, main action |
| Dashed red outline | An ingredient held back in the picture of an answer |
| Amber `#D97706` | Needs approval, ground trial |
| Rose `#E11D48` | NO GO, blocked, allergy |

Color never stands alone: every status has an icon and words.

## Screens

1. Welcome and privacy consent
2. Six questions with a progress bar, then a summary bar that folds away
3. Products
4. Safety and coverage panel with alternatives and one-tap swaps
5. Clinician approval
6. Checkout, order and care card
7. Staff tools: quality, evaluation, creative studio, sales channels and approvals
8. Supplements: ask a question and see the path behind the answer

The decision log, the chat and **Supplements** open from the header. Supplements needs the six questions first, so it can check against the answers.

## Accessibility

Target: WCAG 2.1 AA. Controls are at least 44px high, dialogs use the browser's own focus handling, and motion stops when the user asks for less. An automated axe scan covers the main screens. It can't find every problem, so test with a screen reader before release.
