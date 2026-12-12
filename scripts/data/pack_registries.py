"""Build the registry resource used by the one-file Windows distribution."""
from array import array
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile


def pack_registries(root, output):
    files = sorted((Path(root) / 'resources/data/dumps').glob('rsz*.json'))
    if not files:
        raise FileNotFoundError('No RSZ registries to package')
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, 'w', compression=ZIP_DEFLATED, compresslevel=3) as archive:
        for path in files:
            raw = path.read_bytes()
            if raw.startswith(b'version https://git-lfs.github.com/'):
                raise ValueError(f'Run git lfs pull before packaging {path.name}')
            definitions = json.loads(raw)
            pairs = array('Q', sorted((int(key, 16) << 32) | int(entry['crc'], 16)
                                      for key, entry in definitions.items() if key != 'metadata'))
            if not pairs:
                raise ValueError(f'Empty registry: {path}')
            if sys.byteorder != 'little':
                pairs.byteswap()
            archive.writestr(path.name, raw)
            archive.writestr(path.stem + '.idx', pairs.tobytes())
            del definitions
    return str(output)


if __name__ == '__main__':
    print(pack_registries(Path(__file__).resolve().parents[2], sys.argv[1]))
