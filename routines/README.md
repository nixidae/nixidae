# Routines

Upkeep that this repository needs again and again, written down so that a person or an
agent can start it by name.

| Routine | Does | Run it when |
| --- | --- | --- |
| [docs-catchup](docs-catchup/SKILL.md) | corrects the pages that recent commits made wrong, and writes what they left out | many commits landed |
| [docs-agent-test](docs-agent-test/SKILL.md) | asks an agent that has only the docs to do real tasks, and repairs the pages where it fails | the docs of a project changed a lot |
| [deduplicate](deduplicate/SKILL.md) | merges copied code that must change together | the code index is a month old |
| [backlog-triage](backlog-triage/SKILL.md) | checks old open issues against the code of today | the list of open issues says little |

Each routine is an agent skill: a folder with a `SKILL.md`. Claude Code finds it through a
link in `.claude/skills`. For another agent, say "follow `routines/<name>/SKILL.md`".
A person starts a routine. No schedule does.

nixidae/nixidae#2166 has the ideas for more routines.

## Rules for every routine

A `SKILL.md` does not repeat these. Read them first.

**Before**

- Work in a jj workspace of your own, on the newest `main`.
- The person who starts the routine says how much may run in parallel, and what may land.
  Without an answer: one agent at a time, and nothing lands.
- Read the last record of this routine (see "The record"). Do not judge again what it
  judged, unless the code changed since.

**While it runs**

- Use the cheapest thing that can do a step: first a script, then a small model, then a
  strong one. When a script can do a step that a model does, write the script.
- The code is the authority. A docstring, a comment, a design page, an issue and a commit
  message are claims.
- Run it when you can. When you only read it, say so.
- A new check must fail once on a real fault before it counts.
- Building a failed vivarium test again runs nothing: Nix returns the stored failure. To run
  it again, run its `.driver`.
- Run a slow test that has a time limit on a calm machine. When it fails, run it on `main`
  as well before you decide what caused it.
- Give each finding one verdict: *fixed*, *issue* with its number, or *left* with the
  reason.
- Prefer a fix to an issue. A list of issues that nobody takes is not a result.
- The agent that writes does not check its own work. Give a new agent the result and the
  code, and not the notes of the writer.
- Subagents read and edit files. They use no version control and no `gh`, and start no
  agents.
- A possible security problem goes to the private tracker, nixidae/security, and nowhere
  else. Do not describe it in a commit, a public issue or a record.
- An issue or a pull request where a person from outside takes part: ask before you write
  there.
- When a person must decide, write down the options and take the next item.

**The record**

A run ends with one comment on nixidae/nixidae#2201. The first line is
`<routine> <commit of main>`. Then, in under 25 lines:

- how many items it looked at, and the verdicts, with the reason for each *left*;
- which model did which step, and how many faults the check found in its work;
- what to change in the routine.

This prints the last record of a routine:

```console
$ gh api --paginate repos/nixidae/nixidae/issues/2201/comments \
    --jq '.[].body | select(startswith("docs-catchup "))' | tail -n 30
```

Drop a routine whose last three records found nothing.

## Add a routine

1. Do the work by hand once, and keep the instructions that were necessary.
2. Write `routines/<name>/SKILL.md`: what starts it, the steps, who does each one, and
   when it is done. Put a script in `routines/<name>/scripts/`. A script uses only the
   standard library of Python, and runs from the root of the repository.
3. Link it: `ln --symbolic ../../routines/<name> .claude/skills/<name>`.
4. Add it to the table above.

A step that can run in CI is not a routine. Make it a check.
