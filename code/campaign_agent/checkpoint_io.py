"""Crash-safe local writes for compatible stage checkpoints and response caches."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from .exact_json import dumps
from .ledger_validation import strict_loads


def atomic_file(path, write):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8',newline='') as stream:
        temporary=Path(stream.name)
        try:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary,path)
        directory=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:temporary.unlink(missing_ok=True)


def save(path,data):
    atomic_file(path,lambda stream:stream.write(dumps(data)+'\n'))


def read(path):
    return strict_loads(path.read_text(encoding='utf-8'))


def file_hash(path):
    with path.open('rb') as stream:
        import hashlib
        return hashlib.file_digest(stream,'sha256').hexdigest()


