"""Resolve direct and transitive RSZ references in loose resource trees."""
from functools import lru_cache
import re

from file_handlers.rsz.inspection import load_rsz
from utils.resource_file_utils import normalize_resource_path


def resources(doc):
    return sorted(set(doc._resource_str_map.values()) | set(doc.get_resources_dynamically()))


def userdata(doc):
    return [doc.get_rsz_userdata_string(item) for item in doc.rsz_userdata_infos]


def graph(source, doc, root, recursive):
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f'Resource root is not a directory: {root}')

    @lru_cache(maxsize=256)
    def entries(folder):
        return [(child.name.casefold(), child) for child in folder.iterdir()
                if child.resolve().is_relative_to(root)]

    def candidates(reference):
        path = normalize_resource_path(reference).casefold()
        if ':' in path or any(part in ('', '.', '..') for part in path.split('/')):
            return []
        variants = [path]
        if not path.startswith('natives/'):
            variants.extend(['natives/stm/' + path, 'natives/x64/' + path])
        exact, versioned = set(), set()
        for variant in variants:
            *parents, name = variant.split('/')
            folders = [root]
            for segment in parents:
                folders = [p for d in folders for key, p in entries(d) if key == segment and p.is_dir()]
            for folder in folders:
                for key, entry in entries(folder):
                    if key == name and entry.is_file():
                        exact.add(entry.resolve())
                    elif (key.startswith(name + '.') and re.fullmatch(r'\.\d+(?:\.(?:stm|x64))?', key[len(name):])
                          and entry.is_file()):
                        versioned.add(entry.resolve())
        return sorted(exact or versioned)

    source = source.resolve()
    pending, visited, edges = [source], set(), []
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        visited.add(path)
        current = doc if path == source else load_rsz(path, doc.type_registry)
        for name in sorted(set(resources(current) + userdata(current)) - {''}):
            matches = candidates(name)
            status = 'missing' if not matches else 'resolved' if len(matches) == 1 else 'ambiguous'
            edges.append(dict(source=str(path), reference=name, status=status, matches=list(map(str, matches))))
            if recursive and len(matches) == 1:
                target = matches[0]
                if re.search(r'\.(?:user|pfb|scn)(?:\.\d+)?(?:\.(?:stm|x64))?$', target.name, re.I):
                    pending.append(target)
    return dict(files=len(visited), edges=edges)
