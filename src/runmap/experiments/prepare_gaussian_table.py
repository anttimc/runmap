"""Generate the embedded raw Cartesian guidance slice and its provenance."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

from runmap.experiments.gaussian_eikonal import solve_field
from runmap.experiments.gaussian_cartesian_lookup import extract_table


def prepare(output: Path) -> None:
    field = solve_field(10 / 3, 2.05, .025, 20, alignment_multiple=8)
    table = extract_table(field, 4)
    centre = (table.values.shape[1] - 1) // 2
    steps = int(8 / table.spacing)
    values = table.values[:steps + 1, centre - steps:centre + steps + 1]
    rows, columns = values.shape
    header = struct.pack('<8sIIII', b'RMGCT001', 1, 1, 1, 24)
    directory = struct.pack('<IIQ4d', columns, rows, 72, table.spacing,
                            -steps * table.spacing, table.goal_radius, table.strength)
    payload = header + directory + values.astype('<f4').tobytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    sources = [Path(__file__), Path(__file__).with_name('gaussian_eikonal.py'),
               Path(__file__).with_name('gaussian_cartesian_lookup.py')]
    manifest = {'format': 'RMGCT001', 'normalization': 'unit-baseline-plus-radial-gaussian',
                'strength': table.strength, 'goal_radius': table.goal_radius,
                'spacing': table.spacing, 'x_min': -steps * table.spacing,
                'dimensions': [columns, rows], 'payload_offset': 72,
                'solver_requested_spacing': .025, 'solver_extent': 20, 'stride': 4,
                'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload),
                'numpy': np.__version__,
                'sources': {str(path.relative_to(Path.cwd())): hashlib.sha256(path.read_bytes()).hexdigest()
                            for path in sources}}
    output.with_suffix('.json').write_text(json.dumps(manifest, indent=2) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('rust/data/gaussian-default.bin'))
    prepare(parser.parse_args().output)


if __name__ == '__main__':
    main()
