"""Bounded payload hashing for explicit maintenance operations."""
import hashlib
from pathlib import Path

from ..events import Stopped


def file_hash(path, stop_event=None):
    digest = hashlib.sha256()
    size = 0
    with Path(path).open('rb') as stream:
        while block := stream.read(1024*1024):
            if stop_event is not None and stop_event.is_set():
                raise Stopped
            digest.update(block)
            size += len(block)
    return size,digest.hexdigest()
