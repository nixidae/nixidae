"""In the guest: map the files of a directory, and touch their pages again and again.

With `lend`, it also lends one page of each file to a pipe for 5 ms of each
100 ms. A reclaim that meets such a page waits for it, and lets the other
processes map the page again.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import socket
import sys
import time
from pathlib import Path


class Buffer(ctypes.Structure):
    _fields_ = (("base", ctypes.c_void_p), ("length", ctypes.c_size_t))


libc = ctypes.CDLL(None, use_errno=True)
files = sorted(Path(sys.argv[1]).iterdir())
# A private mapping that may be written gives ctypes the address. Nothing writes to it.
held = [mmap.mmap(os.open(path, os.O_RDONLY), 0, access=mmap.ACCESS_COPY) for path in files]
buffers = (Buffer * len(held))(
    *(Buffer(ctypes.addressof(ctypes.c_char.from_buffer(pages)), mmap.PAGESIZE) for pages in held)
)
lend = "lend" in sys.argv
reader, writer = os.pipe()
turn = 0
while True:
    for pages in held:
        for offset in range(0, len(pages), mmap.PAGESIZE):
            pages[offset]
    if lend:
        lent = libc.vmsplice(writer, buffers, len(buffers), 0)
        if lent < 0:
            raise OSError(ctypes.get_errno(), "vmsplice")
        time.sleep(0.005)
        while lent:
            lent -= len(os.read(reader, lent))
        time.sleep(0.095)
    # An open invalidated the mappings before Linux 7.4.
    os.close(os.open(files[turn % len(files)], os.O_RDONLY))
    turn += 1
    if turn == 1:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as systemd:
            systemd.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"])
