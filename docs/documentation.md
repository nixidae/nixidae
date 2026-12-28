# How the documentation is organised

[nixidae.org](https://nixidae.org/) serves one site per project, under the
project's name, and these pages under `repo/`. Each project keeps its pages in
its own `docs/`. This page says what goes where, and how to build and check it.

## What a README holds

A README is the front page on GitHub and in the exported repository. It holds:

1. what the project is, in one paragraph;
2. one example that works;
3. what a reader needs before the example works, when that is more than Nix;
4. a link to the site, and the licence when it has a licence section.

Everything else is a page of the site. Do not `{include}` a README in a page:
a text that serves as both gets too long for the first and too thin for the
second.

## The sections of a site

`docs/index.md` says in a few sentences what the project is and lists the
pages. Its table of contents uses these captions, in this order. A project
leaves out a section that it does not need.

| caption | answers | example |
| --- | --- | --- |
| Start | How do I get it to do one useful thing? | `getting-started` |
| Guides | How do I do this task? | "Send builds to another machine" |
| Reference | What are all the options, commands or functions? | `options`, `cli`, `api` |
| Explanation | How does it work, and why this way? | `architecture` |
| Contributing | How do I change it? | the file map, test commands |

- **A guide has one task**, and its title names the task. It starts with what
  the reader needs, and ends with how to see that it worked.
- **A reference comes from the code.** Options use `{nix-options}`, Nix
  functions `{nix-functions}`, a command line `{argparse}`, and Python modules
  `autosummary`. `nix/shared/nixidae_reference.py` shows how to call them. A hand-written list of flags goes stale with no error.
- **A terminal session is a recording**, not a picture: `{recording}` plays an asciicast
  (`nix/shared/nixidae_recording.py`). pynix's `docs/recordings.md` shows how to make one.
  Show it in the guide of its feature, and also in the project's `docs/demos.md`, which
  has every recording of the project. That page is the first one under Start.
- **A name of another project's API links to its docs**, when the site lists that
  project in `inventories` (`nix/docs.nix`). A role such as `` :class:`huggorm.AsyncStore` ``
  and a type in a signature become links. In the text of a page, link the URL on
  nixidae.org: it works on GitHub too, and the build of the whole site checks it.
- **A design document that is not built is a proposal**, and its caption says
  so. [Design documents](#design-documents) says what one holds, and where it goes when it is built.
- **Records of an investigation** belong in the issue that they came from. A
  fact that still holds goes to the page or the comment that depends on it.

## What agents read

The build of the whole site also writes the docs as Markdown (`nix/site-markdown.py`):

| file | holds |
| --- | --- |
| `llms.txt` | the projects, each with a link to its own file |
| `<project>/llms.txt` | the pages of a project by caption, each with its first paragraph |
| `<project>/llms-full.txt` | those pages in one file |
| `<project>/<page>.md` | one page |

It comes from the built HTML, so the options, commands and API pages are complete. Write
a page as before, and keep three things in mind:

- **The first paragraph is what an agent chooses by.** It says what the page is for, and
  makes sense on its own.
- **Pages under the captions "Proposals" and "Records" become optional.** So a design that
  is not built belongs under one of them.
- **A picture has no text.** Say in words what it shows. A Graphviz graph is safe: its
  source is in the Markdown.

The build fails when no `llms.txt` leads to a page, or when one links a file that does
not exist.

## Examples

A reader copies the first code block of a page before reading the text.

- An example is complete: a file that evaluates as it stands, or a command that
  runs.
- An example that an outside reader starts from fetches the project with
  `builtins.fetchTarball`, as the getting-started pages do.
- Put the example in a file and show it with `literalinclude`, so that a check
  can run it. The example of a getting-started page is in
  `docs/getting-started/`, and `checks.docExamples` (`nix/doc-examples.nix`)
  runs it against this tree. An example that needs a cluster, a host or a guest
  is evaluated only.

## Architecture pages

`docs/architecture/` explains how a project works. Its first reader knows the
problem and not the code, the protocol or Nix's internals. Such a page follows
one event from its start to its end: a pod starts, a client asks for a build.

1. One paragraph: what starts it, and what exists at the end.
2. The terms that the page needs, one sentence each, before their first use.
3. The graph of the data flow.
4. The steps, in order and with numbers. A step says who acts, what goes in,
   what comes out, and why the step is there. A reader who skips every code
   name still understands it.
5. What happens when a step fails.
6. A table "Where in the code": each step, its file and its definition.

Link a page that already explains a part. Do not say it a second time.

## Design documents

A design document lets others find the mistakes before there is code. Write one before you change
how a program waits, locks, stops, starts, places builds, stores data, trusts or limits. A page in
`docs/architecture/` says what the code does. A design document says why it does it this way, and
what happens when something goes wrong.

**Where it goes.** First look for a page that already covers the part, in `docs/design/` and
`docs/architecture/` of the project, and extend it. For a small change that is one paragraph. A new
page is `docs/design/<part>.md`, named after the part and not after the issue. Two designs that
change the same lock, table or queue belong on one page, or one page owns it and the other links there.

### What it answers

A document comes to its reviewers decided. The author reads the code, tries out what is not clear, and chooses.

Use these as headings, in this order. When one does not apply, say so in one sentence with the
reason: a reviewer cannot tell a question that you left out from one that you forgot. The page is as long as
its waits and failures need. Do not describe code that the design does not touch.

1. **Status.** The first paragraph: proposed, built or replaced, what of it is built, and the issue. Then in
   two or three sentences: the cause, the way that you chose, and what somebody still has to decide.
2. **Problem.** What goes wrong today, for whom, with a measurement: the number, the kind of machine, the date
   and how to measure it again. A public page names no private host. Then the cause, step by step, and for each
   step whether you measured it, read it in the code or guess it. A fact that you do not have: say so, and how to get it.
3. **What exists.** The code, setting or page that already does a part of this, by path and name, and
   why it is not enough. Nothing found: the words that you searched for, and where.
4. **Options.** At least two, with the gain, the cost and the risk of each. Say why you chose one, and for each
   other one why you refused it. One of them is the simplest change that makes the fault impossible, also when you
   do not choose it.
5. **Design.** The parts, in words that a reader who does not know the code can follow, with the name of each
   definition that changes. Then the steps in the order in which they land. Say which step is safe alone, and which
   one is enough when it is urgent. Give each new number, such as a limit or a size, its reason, and say whom it
   can hurt.
6. **Owners.** For each task, lock, connection, row and file that the design adds or changes: who makes it, who
   may change it, and who ends it.
7. **Waits.** The table [below](#waits).
8. **Harm to others.** What one bad client, builder, store or build can do to all others. The answer
   must be "nothing". A delay with a limit is not nothing: put it under Open, with its number, and let the
   maintainer accept it or not.
9. **Seen from outside.** For each failure: the metric, the log line or the command that shows it to an
   operator who does not know the code. Say what the same command shows today, during the fault.
10. **Upgrade.** Old and new version at the same time, data that the old version wrote, and the way back.
11. **Tests.** For each wait and each failure on this page, the test that covers it, and how it must fail
    without the change. When the code is written, say that you saw it fail. Name the tests and pages of today that
    have to change.
12. **Findings.** The table [below](#findings).
13. **Open.** Only what the author cannot decide: money, something that cannot be undone, a harm to others that
    remains. Say who decides it, what you recommend and what you checked. Then what the design leaves out on
    purpose, and what an operator can do until it is built.

### Waits

A wait is each place where one task stops until something else happens: a lock, a queue, a slot, a
reply, a process, a shared result, a sleep before the next try. List every wait that the design adds, and every
old one that now ends in another way, one row each. Search the code for them; do not write them from memory.

| Column | Says |
| --- | --- |
| Who waits, for what | the task and the event, and the definition in the code |
| What ends it | the normal end, and who causes it |
| The other side is cancelled | what wakes the one who waits |
| The other side raises or dies | the same, for an error, a killed process and a lost connection |
| The other side never answers | the limit, with its number, and what happens then |
| The one who waits is cancelled | what it held or was promised, and who gets that now |

The other side can be another machine or a clock. Then "cancelled" does not apply: write "another machine: as
for a lost connection", or "a clock". A restart of either side is a row of its own when a wait can outlive it, as with a row in a database.

An example, for one read that answers many clients: the first question starts it, and all who asked wait for the answer.

| Who waits, for what | What ends it | The other side is cancelled | It raises or dies | It never answers | The one who waits is cancelled |
| --- | --- | --- | --- | --- | --- |
| Each client that asked, for the answer | the read ends and sets the answer | the read is a task of the service and not of the first client, so a client that leaves does not cancel it | each waiter gets the error, and the next question starts a new read | 10 s, then each waiter gets an error | it leaves the list; it was promised nothing, so nobody has to take over |

"Cannot happen" is an answer only with the reason beside it. "It is fast" is not a limit. A wait with no
limit is allowed when its end is certain or a person can end it, and the row says which.

### Findings

Give the document and the code to at least two reviewers who did not write it, before the code. An agent
uses fresh subagents, and does not tell them what it hopes or expects. One looks for faults: orders of
events, failures, limits. One looks for a simpler design and for what exists already. When the code is
written, one more compares it with the document.

A finding is a claim. Check it in the code before you accept or refuse it, and write each one down, also
the ones that you refuse: the next reader has the same idea. Two made-up rows for the shared read above:

| Finding | Answer | Reason |
| --- | --- | --- |
| A client that leaves while it reads takes the answer from all others | accepted | true: a test that cancels the first client hangs. The read is now a task of the service |
| Use one lock for each path instead | refused | the callers ask for different paths, so a lock for each path joins almost no reads (with the number that you measured) |

A long table moves to the issue, and the page links it. A finding that changed the design is also in the
text of the design, so that nobody has to read the table to understand the page.

### From proposal to built page or record

| State | The page | Caption in `docs/index.md` |
| --- | --- | --- |
| Proposed | says what will be done, and what somebody else has to decide | Proposals |
| Partly built | the status names the steps that are built and those that are not | Explanation |
| Built | is rewritten in the present tense, in the commit that completes it: "today" means the code now | Explanation |
| Refused, or replaced by another design | stays as it was; the first lines say why, or what replaced it, with a link | Records |

A built page keeps its options, its waits and its findings. They are the reason why the code is as it is,
and the next change starts from them. What a user needs moves to a guide, and the path of a request moves to
`docs/architecture/`. A security problem that is not fixed never goes into a public page.

### An example

[Bucket path locks across processes](https://nixidae.org/pynixd/design/bucket-path-locks.html) is the closest to
this. Its table says for each lock what a crash does and how the wait ends. It says what happens when a lock is
lost in the middle of the work, what the first upgrade does, and which test fails without the change. It lacks
the options with their costs, the table of owners and the table of findings.
[A hand-over passes unstarted builds to the successor](https://nixidae.org/pynixd/design/handover-queue.html)
shows how to write the options.

## Graphs

A graph is a Graphviz file beside its page, shown with
`{graphviz} name.dot`. Every site has the same look for it
(`nix/shared/nixidae_sphinx.py`), and Graphviz scales it to the text column.

- **Keep it small**: at most about 15 nodes and 600 points wide. A wider graph
  is scaled down until its text is too small. Draw from top to bottom, and
  divide a large flow into two graphs.
- **A label is for the reader**: "Fetch the missing paths", not a function
  name. An edge label says what travels, such as "the store path".
- **A node names its code** in two attributes that the page does not show:
  `file`, a path from the root of the project, then `symbol`, a definition in
  that file (`name` or `Class.method`). The node becomes a link to the file.
  `checks.docGraphs` fails when the file or the definition is gone. It does not
  prove that an edge is true: read the code when you change one.
- **A colour says who acts**, with `style = "rounded,filled"`:

| `fillcolor` | who |
| --- | --- |
| `"#dbeafe"`, blue | the one who asks: a client, a user, the kubelet, the API server |
| `"#dcfce7"`, green | the project that the page explains |
| `"#fef3c7"`, yellow | data at rest: the Nix store, a database, a file, an image |
| `"#ede9fe"`, purple | the kernel, a container runtime, another daemon or machine |
| `"#fee2e2"`, red | a failure or a refusal |

## Prose

- Short sentences, active voice, present tense. Use one word for one thing.
- Write what the software does now. History belongs in the commit.
- Name an issue in words, and give the number as `nixidae/nixidae#N`. A bare
  `#N` links nowhere in an exported repository.
- Docstrings are reStructuredText: see [](docstrings.md).

## Build and check a site

From the root of the repository:

```console
$ nix build --file . pynixd.docs.default      # one project
$ nix build --file . docs.default             # nixidae.org
$ python3 -m http.server --directory result   # read it at http://localhost:8000
```

Sphinx runs with `-W`, so a broken reference or a page in no table of contents
fails the build. `docs.default` then reads every link inside the built site,
from one project to another included, and fails on a page or an anchor that
does not exist. The links out of the site need the network, so
`.github/workflows/links.yml` reads them once a week. By hand:

```console
$ nix run --file . docs.default.links -- result --external
```

A new project joins the site when its `default.nix` has `docs.default`, made
with `nix/shared/sphinx-site.nix`, and `nix/projects.nix` lists it.
