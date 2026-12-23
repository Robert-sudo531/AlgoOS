"""P2 CLI regression; run from any directory with --binary and --root.

Python standard library only. Temporary mutated inputs do not touch examples.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', required=True, type=Path)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    binary = str(args.binary.resolve())
    base = args.root.resolve() / 'planning' / 'examples'
    results = []

    def run(label, command, code, status=None):
        p = subprocess.run([binary, *map(str, command)], capture_output=True, text=True, timeout=30)
        assert p.returncode == code, (label, p.returncode, p.stdout, p.stderr)
        data = json.loads(p.stdout)
        if status:
            assert data['status'] == status, (label, data)
            assert data['kind'] == 'role_model_inspection'
            assert data['deployment_ready'] is False and 'assignments' not in data
        results.append({'label': label, 'exit_code': p.returncode, 'response': data})
        return data

    complete = base / 'role_input_complete.json'
    partial = base / 'role_input_partial.json'
    multi = base / 'role_input_multi_role.json'
    reference = base / 'role_output_reference.json'
    d = run('complete', ['inspect', '--input', complete], 0, 'model_ready')
    work = {w['role']: w for w in d['role_workloads']}
    assert work['compile']['operations'] == 50 and work['eval']['operations'] == 190
    assert work['special']['reference_cpu_work_ms'] == 750
    d = run('partial', ['inspect', '--input', partial], 2, 'needs_information')
    assert '/machines/4/memory_bytes' in {x['path'] for x in d['missing_fields']}
    assert d['machine_resources'][4]['available_memory_bytes'] is None
    run('multi_input', ['inspect', '--input', multi], 0, 'model_ready')
    d = run('multi_reference', ['inspect', '--input', multi, '--plan', reference], 0, 'model_ready')
    assert d['candidate_status'] == 'reference_only'

    with tempfile.TemporaryDirectory(prefix='algoos-p2-cli-') as folder:
        folder = Path(folder)

        def save(name, obj):
            p = folder / name
            p.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
            return p

        x = json.loads(complete.read_text())
        x['workload']['arrival_pattern'] = 'uniform'
        d = run('unknown_uniform_window', ['inspect', '--input', save('uniform.json', x)], 2, 'needs_information')
        assert '/workload/window_ms' in {v['path'] for v in d['missing_fields']}

        c = json.loads(reference.read_text())
        x = deepcopy(c)
        x['machines'][2]['allocations'][1]['cpu_cores'] = 3
        run('shared_cpu_over_budget', ['inspect', '--input', multi, '--plan', save('over.json', x)], 1, 'infeasible')
        x = deepcopy(c)
        x['machines'][0]['fixed_roles'] = []
        run('fixed_control_moved', ['inspect', '--input', multi, '--plan', save('fixed.json', x)], 1, 'invalid_input')
        x = deepcopy(c)
        x['input_sha256'] = 'sha256:' + '0' * 64
        run('wrong_input_hash', ['inspect', '--input', multi, '--plan', save('hash.json', x)], 1, 'invalid_input')

        pretty = folder / 'reformatted.json'
        pretty.write_text(multi.read_text() + '\n', encoding='utf-8')
        run('raw_bytes_hash_binding', ['inspect', '--input', pretty, '--plan', reference], 1, 'invalid_input')
        x = json.loads(multi.read_text())
        x['machines'][2]['cache_bytes'] = None
        inp = save('unknown-cache.json', x)
        updated = deepcopy(c)
        updated['input_sha256'] = 'sha256:' + hashlib.sha256(inp.read_bytes()).hexdigest()
        run('unknown_cache_capacity', ['inspect', '--input', inp, '--plan', save('cache-plan.json', updated)], 2, 'needs_information')

        x = json.loads(complete.read_text())
        x['machines'][2]['cpu_cores'] = True
        run('boolean_capacity', ['inspect', '--input', save('boolean.json', x)], 1, 'invalid_input')
        for label, wire in [('duplicate_keys', '{"kind":1,"kind":2}'), ('nonfinite_number', '{"value":1e999}')]:
            bad = folder / (label + '.json')
            bad.write_text(wire)
            run(label, ['inspect', '--input', bad], 1, 'invalid_input')

    for mode in ['greedy', 'anneal']:
        d = run('legacy_' + mode, [mode, '--input', base.parent / 'example.json', '--seed', 7, '--iterations', 20, '--json'], 0)
        assert d['version'] == 1 and len(d['assignments']) > 0
    report = {'scope': 'P2 CLI/model only; no role optimization or deployment', 'passed_scenarios': len(results), 'results': results}
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('P2 CLI checks passed:', len(results))


if __name__ == '__main__':
    main()
