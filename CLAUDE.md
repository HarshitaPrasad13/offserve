# CLAUDE.md

## Agree on the rules before building

The user decides how the project should behave. Before changing how anything behaves (a new
feature, a changed feature, or a bug fix), agree on the rules first. Do not write code or tests
until the user has approved them.

1. **Write a numbered list of rules** in plain English. Each rule is one thing a user of the
   project can see happen: a command and its output, an HTTP status code, an error message, what
   is stored, what is refused. Include the edge cases (duplicates, missing things, bad input,
   limits). Mark each rule with where it came from:
   - `(you)`: the user asked for it.
   - `(standard)`: it follows an outside standard (OpenAI API format, HTTP conventions,
     security practice). Name the standard.
   - `(suggestion)`: Claude's own choice for a detail nobody specified. Say why in a few words.
2. **Wait for the user to approve** the list, or to change it. Their answer is final. If a new
   question comes up while building, stop and ask; do not decide it silently.
3. **Write the tests from the approved rules, not from the code.** Every rule gets at least one
   test, and each test name says which rule it checks. Tests check behaviour a user could see from
   outside, not internal details like function return values or the exact SQL used.
4. **Then write the code** until those tests pass.

For a bug fix, the first rule describes the correct behaviour, and its test must fail before the
fix and pass after it.

Changes that do not change behaviour (fixing lint or formatting, docs, renaming with no visible
effect) skip the rules list. Say in one line why no rules are needed.

## Keep the change log up to date

After **every** change to this project (code, config, scripts, tests or docs), add an entry to
[docs/change-log.md](docs/change-log.md). Do it in the same piece of work as the change itself,
before saying the work is done.

- Write **one entry per request** from the user, not one per file. If the user asks for more
  changes to the same thing in the same session, update that entry instead of adding a new one.
- Put the **newest entry at the top**, just below the file's introduction.
- Do not list `docs/change-log.md` itself under "Files changed".
- Get the date and time with `TZ=Asia/Kolkata date '+%Y-%m-%d %H:%M IST'` (the machine clock is UTC).
- Write in **plain, simple English**, for a reader who is new to the project, Docker and Linux.
  Explain any technical word the first time it appears.

### Entry format

```markdown
## <Title: a short name for the change>

**Date and time:** <YYYY-MM-DD HH:MM IST>

### What the user wanted
<What the user asked for and why, in their terms. Describe only the intent: the problem they had
or the goal they wanted to reach. Do not describe what was changed here.>

### Agreed rules
<The numbered rules the user approved, copied as approved, with their (you) / (standard) /
(suggestion) marks. Leave this section out for changes that skipped the rules list.>

### What changed
<How the project works differently now, explained simply, as if to someone using it. Do not name
files, functions or line numbers here. Before/after examples (like commands people type) are good.>

### Files changed
- `path/to/file`: <why this file had to change, in one or two simple sentences>
```
