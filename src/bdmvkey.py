from dataclasses import dataclass
import hashlib
import os
from pathlib import PureWindowsPath
import re

@dataclass(kw_only=True, frozen=True, eq=True)
class BdmvKey:
    name: str
    hash: str | None

    def identifier(self):
        return self.hash or self.name
    
@dataclass(kw_only=True, frozen=True, eq=True)
class BdmvTitleKey:
    bdmv: BdmvKey
    title: str
    split: str | None
    split_index: int | None

def identify_bdmv_path(name: str, path: str) -> dict[BdmvKey, str]:
    identifiers = dict[BdmvKey, str]()
    identifiers[BdmvKey(name=name, hash=None)] = "Name Only"
    if os.path.isfile(path): return identifiers
    unit_key_hash = get_file_hash(os.path.join(path, "MAKEMKV", "AACS", "Unit_Key_RO.inf"))
    if unit_key_hash: identifiers[BdmvKey(name=name, hash=unit_key_hash)] = "Unit_Key_RO.inf"
    pattern = re.compile(r"[\\/]BDMV[\\/]META[\\/]DL[\\/]bdmt[^\\/]*\.xml$", re.IGNORECASE)
    paths = get_all_files(os.path.join(path, "BDMV"))
    hash = get_paths_hash(path, paths, pattern)
    if hash: identifiers[BdmvKey(name=name, hash=hash)] = "BDMV"
    return identifiers

def parse_bdmv_key(key: str) -> BdmvKey:
    keys = [s.strip() for s in key.split(":")]
    return BdmvKey(name=keys[0], hash=keys[1] if len(keys) > 1 else None)

def parse_bdmv_title_key(bdmv: BdmvKey, title: str) -> BdmvTitleKey:
    pattern = re.compile(r"^([^\[]+)\[([^\|\]]+)(?:\|(\d+))?\]$", re.IGNORECASE)
    match = pattern.search(title)
    if not match: return BdmvTitleKey(bdmv=bdmv, title=title, split=None, split_index=None)
    title_name, split, split_index = match.groups()
    if not split_index: return BdmvTitleKey(bdmv=bdmv, title=str(title_name), split=str(split), split_index=None)
    return BdmvTitleKey(bdmv=bdmv, title=str(title_name), split=str(split), split_index=int(split_index))

def get_file_hash(path: str) -> str:
    if not os.path.isfile(path): return None
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha1").hexdigest()

def get_paths_hash(root: str, paths: list[str], content_pattern: re.Pattern) -> str:
    if not paths: return None
    hash = hashlib.sha1()
    for path in sorted(paths):
        normalized = os.path.normpath(os.path.relpath(path, root))
        if os.path.sep == '\\': normalized = PureWindowsPath(normalized).as_posix()
        hash.update(normalized.encode())
        hash.update(b'\0')
        hash.update(str(os.path.getsize(path)).encode())
        hash.update(b'\0')
        if not content_pattern.search(path): continue
        with open(path, "rb") as file:
            hash.update(file.read())
            hash.update(b'\0')
    return hash.hexdigest()

def get_all_files(path: str) -> list[str]:
    if os.path.isfile(path): return [path]
    if not os.path.isdir(path): return []
    found_files = list[str]()
    for directory, _, files in os.walk(path):
        found_files += [os.path.join(directory, file) for file in files]
    return found_files
