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
  so. When it is built, what a reader needs moves to Explanation.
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
