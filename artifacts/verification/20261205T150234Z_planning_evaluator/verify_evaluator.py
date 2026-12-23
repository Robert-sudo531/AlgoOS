"""P3.1 CLI and existing Python policy parity; standard library only."""
import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--policy-file', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--sample-output', type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve()
    root = args.root.resolve()
    base = root / 'planning/examples'
    records = []

    def run(label, command, code, status):
        p = subprocess.run([str(binary), *map(str, command)], capture_output=True, text=True, timeout=30)
        assert p.returncode == code, (label, p.returncode, p.stdout, p.stderr)
        data = json.loads(p.stdout)
        assert data['kind'] == 'role_plan_evaluation' and data['status'] == status, (label, data)
        assert data['deployment_ready'] is False and 'assignments' not in data
        if status != 'evaluated':
            assert data['estimated_metrics'] is None, (label, data)
        records.append({'label': label, 'exit_code': code, 'status': status, 'metrics': data['estimated_metrics']})
        return data

    inp = base / 'role_input_evaluation.json'
    plan = base / 'role_candidate_evaluation.json'
    command = ['evaluate', '--input', inp, '--plan', plan]
    sample = run('given_reference', command, 0, 'evaluated')
    assert sample['candidate_status'] == 'reference_only'
    assert 'synthetic_trace' not in sample
    assert sample == run('deterministic_repeat', command, 0, 'evaluated')
    roles = {x['role']: x for x in sample['evaluated_roles']}
    assert [roles[x]['operations'] for x in ['compile', 'eval', 'special']] == [50, 190, 30]
    assert sum(x['reference_cpu_work_ms'] for x in roles.values()) == 39050
    assert sample['estimated_metrics']['estimated_upload_bytes'] == 327680
    assert roles['compile']['download_bytes'] == 51200
    trace = run('synthetic_trace', command + ['--trace'], 0, 'evaluated')
    assert len(trace['synthetic_trace']) == 270
    jobs = {j['synthetic_job']: j for j in trace['synthetic_trace']}
    for j in jobs.values():
        if j['dependency'] is not None:
            assert jobs[j['dependency']]['finish_ms'] <= j['ready_ms']
    for direction, field in [('download', 'estimated_download_bytes'), ('upload', 'estimated_upload_bytes')]:
        assert sum(t['bytes'] for t in trace['synthetic_transfers'] if t['direction'] == direction) == sample['estimated_metrics'][field]
    run('original_P1_sample_needs_sizes', ['evaluate', '--input', base/'role_input_multi_role.json', '--plan', base/'role_output_reference.json'], 2, 'needs_information')
    original_input = json.loads(inp.read_text())
    original_plan = json.loads(plan.read_text())
    with tempfile.TemporaryDirectory(prefix='algoos-p31-') as d:
        d = Path(d)

        def variant(label, change_input=lambda x: None, change_plan=lambda x: None, code=2, status='needs_information'):
            x, c = deepcopy(original_input), deepcopy(original_plan)
            change_input(x)
            p = d / (label + '-input.json')
            p.write_text(json.dumps(x, ensure_ascii=False), encoding='utf-8')
            c['input_sha256'] = 'sha256:' + hashlib.sha256(p.read_bytes()).hexdigest()
            change_plan(c)
            q = d / (label + '-plan.json')
            q.write_text(json.dumps(c, ensure_ascii=False), encoding='utf-8')
            return run(label, ['evaluate', '--input', p, '--plan', q], code, status)

        variant('unknown_binary', lambda x: x['problems'][0]['artifacts'].update(binary_bytes=None))
        variant('unknown_answer', lambda x: x['problems'][0]['artifacts'].update(answer_bytes_per_case=None))
        variant('unknown_checker', lambda x: x['problems'][1]['artifacts'].update(checker_bytes=None))
        variant('boolean_binary', lambda x: x['problems'][0]['artifacts'].update(binary_bytes=True), code=1, status='invalid_input')
        variant('normal_with_checker', lambda x: x['problems'][0]['artifacts'].update(checker_bytes=100), code=1, status='invalid_input')
        variant('shared_cpu_exceeded', change_plan=lambda x: x['machines'][2]['allocations'][1].update(cpu_cores=3), code=1, status='infeasible')
        variant('missing_special_role', change_plan=lambda x: x['machines'][3]['allocations'].pop(), code=1, status='infeasible')
        variant('wrong_hash', change_plan=lambda x: x.update(input_sha256='sha256:'+'0'*64), code=1, status='invalid_input')
        variant('uniform_arrivals', lambda x: x['workload'].update(arrival_pattern='uniform',window_ms=10000), code=0, status='evaluated')
        variant('bounded_expansion', lambda x: x['problems'][0].update(expected_submissions=20001), code=1, status='model_limit')
    run('missing_plan_argument', ['evaluate', '--input', inp], 1, 'invalid_input')

    sys.dont_write_bytecode = True
    policy_file = args.policy_file or root / 'nodes/control/python/algoos_algorithms/policies.py'
    spec = importlib.util.spec_from_file_location('planning_policy_reference', policy_file)
    policy = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = policy
    spec.loader.exec_module(policy)
    vectors = json.loads(subprocess.check_output([str(binary.with_name('algoos-role-evaluator-tests')), '--policy-vectors'], text=True))
    for i, v in enumerate(vectors):
        cases = [policy.ReadyCase(file_id=str(c['key']), test_id=str(c['sequence']), sequence=c['sequence'], enqueue_seq=c['enqueue_seq'], estimate_ms=c['estimate_ms'], bin_hash=c['bin_hash'], bundle_hash=c['bundle_hash']) for c in v['cases']]
        nodes = [policy.NodeState(node_id=n['node_id'],slots=n['slots'],running=n['running'],load_score=n['load_score'],cached_hashes=tuple(n['cached_hashes'])) for n in v['nodes']]
        try:
            y = policy.assign(cases, nodes, 'cache_aware', now_ms=0)
        except ValueError:
            assert v['choice'] is None
            continue
        node_key = next(n['key'] for n in v['nodes'] if n['node_id'] == y.node_id)
        assert v['choice'] == {'case':int(y.case.file_id),'node':node_key,'score':y.score,'cache_hit':y.cache_hit}, i
    report = {'status':'PASSED','scope':'P3.1 given-candidate evaluator only','cli_scenarios':len(records),'python_policy_snapshots':len(vectors),'synthetic_operations':270,'results':records}
    if args.output:
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if args.sample_output:
        args.sample_output.write_text(json.dumps(sample,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f"P3.1 CLI scenarios: {len(records)} passed; Python cache_aware snapshots: {len(vectors)} passed")


if __name__ == '__main__':
    main()
