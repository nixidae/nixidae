# Docstrings

Each project's API reference comes from its docstrings. Sphinx reads a
docstring as reStructuredText (reST), so write docstrings in reST, not in
Markdown. napoleon converts the Google sections (`Args:`, `Returns:`) to
reST first.

This page gives the rules. The left column shows the Markdown form, the
right column shows the reST form to write.

## Inline markup

| Markdown | reST | When |
| --- | --- | --- |
| `` `Store` `` | ``:class:`Store` `` | a Python class |
| `` `connect()` `` | ``:func:`connect` `` | a Python function; Sphinx adds the `()` |
| `` `Store.open()` `` | ``:meth:`Store.open` `` | a method |
| `` `Store.uri` `` | ``:attr:`Store.uri` `` | an attribute or a property |
| `` `huggorm.store` `` | ``:mod:`huggorm.store` `` | a module |
| `` `StoreError` `` | ``:exc:`StoreError` `` | an exception class |
| `` `MAX_JOBS` `` | ``:data:`MAX_JOBS` `` | a module constant |
| `` `x` `` | ``:obj:`x` `` | a Python name of a kind you do not know |
| `` `--max-jobs` `` | ` ``--max-jobs`` ` | anything that is not a Python name |
| `**bold**` | `**bold**` | no change |
| `*word*` | `*word*` | no change; also for a parameter name in prose |
| `[text](https://x)` | `` `text <https://x>`__ `` | a link; two underscores |

- Write the Python name as the source writes it. Sphinx finds a short name
  in the current module and class. A `~` in front shows only the last part:
  ``:class:`~huggorm.store.Store` `` shows `Store`.
- "Not a Python name" includes a C++ or Nix identifier (`Derivation::unparse`,
  `pkgs.hello`), a file path, a command, a flag, a value, an expression and
  a dict shape. These take double backticks.
- A single backtick pair alone is not valid here. Every inline code span is
  either a role or a double-backtick literal.
- A letter directly after a role or a literal needs an escaped space:
  ` ``Store``\\ s ` in a normal string, ` ``Store``\ s ` in a raw string.
- A decorator keeps its `@` as a literal: ` ``@dataclass`` `.
- No code inside bold or italic text: reST cannot nest inline markup.
  Drop the bold or italic markers around a span that holds code.

## Blocks

A list has a blank line before it and after it. A continuation line starts
under the item text:

```rst
The scheduler keeps two queues:

- the ready queue, ordered by priority
  and then by age;
- the blocked queue.
```

A code block follows a paragraph that ends with `::`. Indent the block by
four spaces, with a blank line before it and after it:

```rst
Pass the store URI::

    session.store(uri="daemon")
```

- Write `Example::` for a paragraph that is only a label.
- An indented block without `::` is a block quote. Use one only for a
  quotation.
- A line, then an indented line with no blank line between, is a definition
  list. Use one only for a term and its definition.
- No section titles inside a docstring. A bold label on its own line,
  `**Title**`, marks a part of a long one.

## Attribute comments

A `#:` comment before an assignment is the attribute's docstring, and
Sphinx renders it. The same rules apply to it.

## Google sections

Keep the Google sections as they are: `Args:`, `Returns:`, `Yields:`,
`Raises:`, `Attributes:`, `Example:`, `Note:`. napoleon converts them. The
inline rules above apply inside each entry.

## Converting an existing docstring

Change the markup only. Keep the words, the sentence order and the line
wrapping. Change no code and no comment.

- Convert the spans that already have backticks. Leave plain text plain,
  even a word that looks like code.
- A Python name gets a role whatever package defines it: this project, a
  sibling project or the standard library.
- A line may grow by the role text. Do not rewrap the paragraph for it.
