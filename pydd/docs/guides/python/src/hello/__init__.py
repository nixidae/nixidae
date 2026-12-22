"""Print how much memory this machine has."""

import humanize
import psutil


def main() -> None:
    print(humanize.naturalsize(psutil.virtual_memory().total, binary=True))
