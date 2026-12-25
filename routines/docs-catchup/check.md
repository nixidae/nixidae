# Brief for the checker

Another agent edited documentation. Assume that some of it is wrong, and find it. Your task
names a diff: judge its added and changed lines, each in its page. The code in the workspace
is the authority. Do not read the notes of the writer.

1. **Facts.** For each statement about behaviour, find the code that decides it: defaults,
   conditions, numbers, order, commands, printed lines, field names, "only", "never",
   "always", and what happens in a failure. Judge it *true*, *wrong*, *misleading* or
   *unprovable*. Check that each command, option, metric, log event and link exists.
2. **The reader.** Read each new section as a user who did not write the project. Where can
   they not act on it? Which word comes before its explanation? What is missing?

Correct what you can prove, in the style of the page. Text only. Leave alone what is true,
also when you would write it in another way.

Report in under 25 lines: how many statements you checked; each correction with the file,
what it said, what it says and the evidence as `file:line`; what stays unprovable.
