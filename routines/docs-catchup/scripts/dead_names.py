"""List the quoted names in the docstrings of SOURCE that no code of the repository holds.

Run from the root of the repository: ``python3 dead_names.py SOURCE [DIRECTORY...]``. Each DIRECTORY is more code
that a docstring may name, such as the source of a dependency. A line is a lead, not a fault.
"""

from __future__ import annotations

import ast
import builtins
import re
import subprocess
import sys
from pathlib import Path

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
QUOTED = re.compile(r"(?::[a-z:]+:)?`+([^`\n]+?)`+")
NAME = re.compile(r"[A-Za-z_]\w*(?:(?:\.|::|->|-)[A-Za-z_]\w*)*(?:\(\))?")
CODE = frozenset(
    [
        ".c",
        ".cc",
        ".cpp",
        ".css",
        ".fish",
        ".go",
        ".h",
        ".hh",
        ".hpp",
        ".in",
        ".js",
        ".json",
        ".l",
        ".nix",
        ".proto",
        ".py",
        ".rs",
        ".sh",
        ".sql",
        ".tcss",
        ".toml",
        ".ts",
        ".y",
        ".yaml",
        ".yml",
    ]
)


def docstrings(tree: ast.AST) -> list[ast.Constant]:
    """Each string that stands alone as a statement: a docstring, or the text after an attribute."""
    return [
        item.value
        for node in ast.walk(tree)
        if isinstance(body := getattr(node, "body", None), list)
        for item in body
        if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str)
    ]


def main() -> None:
    source, extra = sys.argv[1], sys.argv[2:]
    words: set[str] = set(dir(builtins))
    texts: list[tuple[str, int, str]] = []
    tracked = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    for name in tracked:
        path = Path(name)
        if path.suffix not in CODE or not path.is_file():
            continue
        words.update(WORD.findall(name))
        text = path.read_text(errors="replace")
        if path.suffix == ".py":
            try:
                strings = docstrings(ast.parse(text))
            except SyntaxError:
                strings = []
            lines = text.split("\n")
            for string in strings:
                if name.startswith(f"{source}/") and "/tests/" not in name:
                    texts.append((name, string.lineno, str(string.value)))
                for index in range(string.lineno - 1, string.end_lineno or string.lineno):
                    lines[index] = ""
            text = "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in lines)
        words.update(WORD.findall(text))
    for directory in extra:
        for path in Path(directory).rglob("*"):
            if path.suffix in CODE and path.is_file():
                words.update(WORD.findall(path.read_text(errors="replace")))
    seen: set[tuple[str, str]] = set()
    for name, line, text in texts:
        for match in QUOTED.finditer(text):
            token = re.sub(r"^~|\s*<.*>$", "", match.group(1))
            absent = [word for word in WORD.findall(token) if word not in words] if NAME.fullmatch(token) else []
            if absent and (name, token) not in seen:
                seen.add((name, token))
                print(f"{name}:{line + text[: match.start()].count(chr(10))}: {token}")


if __name__ == "__main__":
    main()
