"""Stage single-resource CLI edits, then publish their verified outputs together."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from services.file_io import check_output, publish_files
from .runtime import mutation_parser, run_operation


def register(domains, root):
    parser = mutation_parser(domains, 'plan', 'Build a JSON plan of resource edits into a directory')
    parser.set_defaults(kind='bundle', command='plan', run=lambda args: build(args, root))


def build(args, root):
    path = args.source.resolve()
    folder = args.output.resolve()
    plan = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(plan, list) or not plan:
        raise ValueError('Expected a nonempty list of edit jobs')
    results, inputs, outputs = [], {path}, {}
    with TemporaryDirectory(prefix='reasy-plan-') as tmp:
        for i, job in enumerate(plan):
            try:
                if not isinstance(job, dict) or set(job) != {'source', 'output', 'steps'}:
                    raise ValueError('Expected source, output and steps')
                if not all(isinstance(job[k], str) and job[k] for k in ('source', 'output')):
                    raise ValueError('Expected file paths')
                source = (path.parent / job['source']).resolve()
                destination = (folder / job['output']).resolve()
                if (not destination.is_relative_to(folder) or destination == folder
                        or destination in outputs or Path(job['output']).anchor):
                    raise ValueError('Expected a unique relative output inside the destination')
                inputs.add(source)
                steps = job['steps']
                if not isinstance(steps, list) or not steps:
                    raise ValueError('Expected a nonempty step list')
                current = source
                actions = []
                for n, step in enumerate(steps):
                    if not isinstance(step, list) or len(step) < 2 or not all(isinstance(v, str) for v in step):
                        raise ValueError('Each step needs a domain, command and string arguments')
                    candidate = Path(tmp) / str(i) / str(n) / source.name
                    try:
                        op = root.parse_args([*step[:2], str(current), '-o', str(candidate), *step[2:]])
                    except SystemExit as exc:
                        raise ValueError(f'Step {n} must specify an edit') from exc
                    if (op.kind != 'write' or op.source != current or op.output != candidate
                            or op.dry_run or op.command != step[1]):
                        raise ValueError('Use single-file edits without source, output or dry-run')
                    for key, value in vars(op).items():
                        if isinstance(value, Path) and not value.is_absolute():
                            setattr(op, key, (path.parent / value).resolve())
                        elif isinstance(value, list):
                            setattr(op, key, [(path.parent / v).resolve() if isinstance(v, Path) else v for v in value])
                    if getattr(op, 'extra_inputs', None):
                        inputs.update(Path(v).resolve() for v in op.extra_inputs(op) if v is not None)
                    result = run_operation(op)
                    actions.append({'command': step[:2], 'details': result.details})
                    if n + 1 < len(steps):
                        candidate.parent.mkdir(parents=True)
                        candidate.write_bytes(result.data)
                        current = candidate
                outputs[destination] = result.data
                results.append(dict(source=str(source), output=str(destination), steps=actions,
                                    sha256=hashlib.sha256(result.data).hexdigest()))
            except (ValueError, OSError, KeyError, IndexError, AssertionError) as exc:
                raise ValueError(f'Job {i}: {exc}') from exc
        for dest in outputs:
            check_output(dest, inputs)
            if dest.exists() and not dest.is_file() or any(p in outputs for p in dest.parents):
                raise ValueError(f'Invalid output file: {dest}')
        if not args.dry_run:
            publish_files(outputs, inputs=inputs)
    return {'jobs': results, 'dry_run': args.dry_run}
