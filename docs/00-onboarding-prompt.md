# 00. Onboarding prompt for Claude Code

Read this when: you open this project in Claude Code for the first time.
Paste the block below as your first message in Claude Code (VS Code), with the terminal in `D:\flowhcm`.

```text
You are taking over InovioHCM from the AI agent that built it. All of its knowledge is written down in this repository. Load it completely before doing anything else, then keep it current.

1. Locate the pack. If `D:\flowhcm\CLAUDE.md` and `D:\flowhcm\docs\12-status.md` exist, use them. Otherwise extract `D:\flowhcm\InovioHCM-docs-pack.zip` into `D:\flowhcm` (it contains CLAUDE.md, docs/, .claude/commands/) without overwriting newer files.

2. Read, in this order, every file in full (do not skim, do not stop after the first few):
   - CLAUDE.md
   - docs/12-status.md, docs/13-known-issues.md, docs/11-history.md, docs/07-decisions.md
   - docs/01-info.md, docs/02-strategy.md, docs/03-architecture.md, docs/04-data-model.md, docs/05-api.md
   - docs/06-logics/README.md and then every file in docs/06-logics/
   - docs/08-conventions.md, docs/09-setup.md, docs/10-testing.md, docs/14-roadmap.md, docs/15-integrations.md, docs/16-glossary.md, docs/17-routes.md
   - docs/PROJECT_FLOW.md
   - .claude/commands/new-feature.md, review.md, update-docs.md

3. Then confirm the code matches the docs: read backend/app/core/config.py, backend/app/core/permissions.py, backend/app/services/access.py, backend/app/services/attendance.py, backend/app/services/punches.py, backend/app/services/payroll.py, backend/app/services/entity.py, src/lib/access.ts, src/lib/dates.ts, src/data/screens.ts, and `git log --oneline | head -20`. Note any place where the docs and the code disagree.

4. Save what you learned so it survives your own context limit. Write a project memory with: the owner's working habits (QA by screenshot batches, exact FlowHCM parity, commit and push only when asked, native date/time inputs, browser verification), the live data facts from docs/12-status.md and docs/13-known-issues.md, the two biometric device addresses, the branch and remote, and where this pack lives. Also store the business rules from docs/PROJECT_FLOW.md section 5 and section 5a.

5. Prove the handover: without asking me anything, reply with (a) a 15-line summary of what the system is and how it is built, (b) the exact commands to start the backend and frontend and run the tests, (c) the five most important rules from CLAUDE.md in your own words, (d) the current status: done, in progress, not started, broken, (e) the open [UNKNOWN] and [ASSUMED] items you found in the docs, (f) any mismatch between docs and code from step 3.

6. Strict rule: do not change any existing code of the project while onboarding, and afterwards never modify, refactor, rename, reformat or delete existing code, files, migrations, data or configuration unless I explicitly ask for that exact change. Steps 1 to 5 are read-only apart from extracting the zip (if needed) and writing your memory notes. If you believe a change is needed, describe it and wait for my approval.

7. From now on, for every task: follow .claude/commands/new-feature.md for new work, run .claude/commands/review.md before you finish, and run .claude/commands/update-docs.md so docs/12-status.md, docs/11-history.md, docs/07-decisions.md and the module file in docs/06-logics/ stay true. Verify every UI change in the browser. Never commit or push unless I ask.
```

What this does and does not transfer: Claude Code will hold everything written in the pack and the code. It cannot inherit the literal conversation of the previous agent; the pack is the record of it, so anything missing from the pack is lost unless you add it. Keep the pack updated with `/update-docs` after each change.
