# Skills Content Studio: design system

Mode: Operate. A working production tool for Magic teams and client approvers; brand lives in precise details.

## Color (Restrained, brand-pinned)
- Ink `#18180A`: workspace rail, read-only and lock bars, next-step bar when the step belongs to someone else.
- Magic purple `#4404BF`: primary actions, current selection, stage progress, "your next step". Never decoration.
- Shades: deep `#3E0AB7` (hover), `#B49BF5` (done stages, focus hints), lavender `#D2C1FF` (text on ink, selection), tints `#ECE5FF` `#F3EEFF` `#F8F5FF`.
- Neutrals: ground `#F6F5F9`, surfaces `#FFFFFF`, lines `#E6E3EC` / `#EFEDF3`, text `#1A1A22`, secondary `#3D3B47`, muted `#5C5C66`, faint `#8A8794` (captions only, never body).
- State pills: ok = purple, warn = lavender tint with ink text, bad = ink. No colors outside the Magic palette.

## Type
- Poppins, one family. Fixed scale: 12 / 13 / 14 (body) / 15.5 / 18 / 22 / 26 (page title). Weights 400, 500, 600.
- Tabular numerals in every table and figure. Sentence-case labels; no uppercase tracking, no eyebrow labels.

## Shape and depth
- Radii: 8px controls, 12px surfaces, 999px pills. Hairline borders plus a soft offset shadow on work surfaces.
- Motion 150-200ms, exponential ease-out, state only. Reduced-motion respected.

## Navigation model (three clicks to any page)
1. Rail: Programs, My work, Portfolio, Library, AI, Admin (by permission).
2. Program menu: Plan / Make / Run / Evidence, numbered stage nodes (check when done, filled when current), count badges for decisions waiting.
3. The open section lists its pages inline; sections with more than five pages show named groups (Design: Structure, Method, Time and interaction, Checks).
- Jump to (Ctrl K / Cmd K): any Program, section or page in two keystrokes; the current Program ranks first.
- Next-step bar under every Program title: one action, its owner, purple when it is yours.
- Below 1100px the Program menu folds away and the section's pages become a pill row.

## Sign-in
Drenched Magic purple brand field with the dotted-ring motif (the only place the ring appears), the three-stage product line, and a quiet form on the neutral ground.

## Figma
Design source: "Skills Content Studio - Product Screens" (Figma, drafts). Foundations page holds the variables (color, space, radius), Poppins text styles, the surface elevation style and the shared components (buttons, pills, KPI tile, rail, top bar, next-step bar). Studio screens: Library, Insights, Development asset board, Improvement tickets, Design Studio grid, Quality release standard, Admin people, AI governance, Insights reports, Audit activity. Learner mode: course home, lesson player.

## Learner view
Full screen at /p/{id}/learn, no studio chrome: course home, lesson player (outline, reading column, study assistant) and My progress. Staff preview any learner from the cohort; in production learners arrive from the LMS through LTI 1.3.
