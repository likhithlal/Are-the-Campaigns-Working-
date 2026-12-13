"""Explicit future archive member policy; no archive is created in M4A."""
from pathlib import Path
from .config import parse_env_file
from .models import DataError

EXCLUDED_DIRECTORIES={'.git','__pycache__','.venv','venv','node_modules','dataset','work'}
EXCLUDED_FILES={'log.txt','output.csv','code.zip','agent-trace.zip','chat_transcript.zip'}


def archive_members(staging_root):
    root=Path(staging_root).resolve();members=[]
    for path in sorted(root.rglob('*')):
        relative=path.relative_to(root)
        if path.is_symlink():continue
        if not path.is_file() or any(p in EXCLUDED_DIRECTORIES for p in relative.parts):continue
        if path.name in EXCLUDED_FILES or path.suffix in {'.pyc','.pyo','.pem','.key','.p12'}:continue
        if path.name.startswith('.env'):
            if path.name!='.env.example':continue
            settings=parse_env_file(path)
            if any(value for name,value in settings.items() if name.endswith(('_KEY','_TOKEN','_SECRET'))):
                raise DataError('Archive configuration template contains a credential value')
        members.append(relative.as_posix())
    return members
