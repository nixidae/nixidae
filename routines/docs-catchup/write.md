# Brief for the writer

You bring the documentation up to date with some commits. Your task names the commits and
the project. Read the shared rules and the project's section in `CLAUDE.md`, and
`docs/documentation.md`.

The code in the workspace is the authority. A later commit can undo an earlier one.

For each change that a user can see:

- Is a page, a graph, an option description, a `--help` text, a glossary entry, a README, a
  changelog, an agent skill or a line of `CLAUDE.md` wrong? Search for the old names, words
  and numbers.
- Does a user need something that no page says? A design page does not count: users do not
  read it. Can a user find it from the guide where they would look?
- Does a design page say "planned" about something that is built, or the reverse?

Then edit:

- Correct wrong text first. Prefer the page that exists, and a new section to a new page.
  Ask before you write a new page.
- Write for the decision of the reader: what it does for them, when it applies, how to turn
  it on or off, and what they see when it fails.
- Describe the present. "Now", "no longer" and "new" are wrong words, except in a changelog.
- Change text only, no statement of code. Settings and option pages come from docstrings and
  descriptions in the code: edit those.
- Add an example only when you evaluated or ran it. Say how.
- Do not edit `CLAUDE.md`, `*/nix/shared/`, `.github/workflows/` or a generated file. Report
  what they need.
- A bug in the code: do not fix it. Report `file:line`, what happens, and whether you ran it.

Report in under 35 lines: what was wrong or missing in each file, with the commit; what you
checked and found right; what needs the main agent; bugs; statements that you could not
prove.
