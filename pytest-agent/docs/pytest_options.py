"""The options that the plugin adds to pytest, as a parser that the reference renders."""

from __future__ import annotations

import argparse
from typing import cast

import pytest

from pytest_agent.plugin import pytest_addoption


class Options:
    """The part of ``pytest.Parser`` that the plugin calls: the arguments are argparse's."""

    def __init__(self, parser: argparse.ArgumentParser) -> None:
        self.addoption = parser.add_argument

    def getgroup(self, _name: str, _description: str) -> Options:
        return self


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="The options that pytest-agent adds to pytest.")
    pytest_addoption(cast("pytest.Parser", Options(parser)))
    return parser
