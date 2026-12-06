"""P3.2 CLI, serialized-plan re-evaluation and budget regression (stdlib)."""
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
    parser.add_argument('--sample-plan', type=Path)
    parser.add_argument('--sample-report', type=Path)
    parser.add_argument('--schema-check', action='store_true', help='optional jsonschema dependency')
    args = parser.parse_args()
    binary = str(args.binary.resolve())
    root = args.root.resolve()
    fixture = root/'planning/examples/role_input_evaluation.json'
    records = []
    validator = None
    if args.schema_check:
        from jsonschema import Draft202012Validator
        schema=json.loads((root/'planning/schemas/role_output_v2.schema.json').read_text())
        Draft202012Validator.check_schema(schema)
        validator=Draft202012Validator(schema)

    def run(label, command, code, status, kind='role_deployment_plan'):
        p = subprocess.run([binary, *map(str, command)], capture_output=True, text=True, timeout=60)
        assert p.returncode == code, (label, p.returncode, p.stdout, p.stderr)
        x = json.loads(p.stdout)
        assert x['kind'] == kind and x['status'] == status, (label, x)
        assert 'assignments' not in x
        if kind == 'role_deployment_plan':
            if validator:validator.validate(x)
            assert x['algorithm'] == 'greedy' and x['seed'] == 0 and x['example_only'] is False
            if status != 'ready':
                assert x['estimated_metrics'] is None
        records.append({'label':label,'exit_code':code,'kind':kind,'status':status,'metrics':x.get('estimated_metrics')})
        return x

    with tempfile.TemporaryDirectory(prefix='algoos-p32-cli-') as d:
        d = Path(d)
        report_file = d/'comparison.json'
        command = ['roles-greedy','--input',fixture,'--report',report_file]
        sample = run('best_three_variants',command,0,'ready')
        report = json.loads(report_file.read_text())
        assert report['status']=='ready' and report['deployment_executed'] is False
        assert len(report['variants'])==3 and report['evaluations']==sample['iterations']
        assert sample['input_sha256']=='sha256:'+hashlib.sha256(fixture.read_bytes()).hexdigest()
        forecasts = [v['best_metrics']['estimated_makespan_ms'] for v in report['variants'] if v['best_metrics']]
        assert sample['estimated_metrics']['estimated_makespan_ms']==min(forecasts)
        for v in report['variants']:
            assert v['evaluations']<=32 and v['evaluations']==len(v['trials'])
            if v['best_metrics']:
                assert v['best_metrics']['estimated_makespan_ms']<=v['initial_metrics']['estimated_makespan_ms']
        assert sample==run('deterministic_repeat',command,0,'ready')
        assert report==json.loads(report_file.read_text())
        plan = d/'deployment_plan.json'
        plan.write_text(json.dumps(sample,ensure_ascii=False),encoding='utf-8')
        run('P2_roundtrip_validation',['inspect','--input',fixture,'--plan',plan],0,'model_ready','role_model_inspection')
        checked = run('P31_independent_evaluation',['evaluate','--input',fixture,'--plan',plan],0,'evaluated','role_plan_evaluation')
        for k in ['estimated_makespan_ms','estimated_download_bytes']:
            assert checked['estimated_metrics'][k]==sample['estimated_metrics'][k]
        assert checked['configuration_sha256']==report['configuration_sha256']
        for variant in ['balanced','compute_first','network_first']:
            r = d/(variant+'.json')
            p = run('one_evaluation_'+variant,['roles-greedy','--input',fixture,'--variant',variant,'--budget',1,'--report',r],0,'ready')
            assert p['iterations']==1 and p['variant']==variant
            assert json.loads(r.read_text())['variants'][0]['evaluations']==1
        base = root/'planning/examples'
        run('incomplete_input',['roles-greedy','--input',base/'role_input_partial.json'],2,'needs_information')
        run('missing_artifact_sizes',['roles-greedy','--input',base/'role_input_multi_role.json'],2,'needs_information')
        original = json.loads(fixture.read_text())

        def variant(label, change, code, status):
            x=deepcopy(original);change(x);p=d/(label+'.json')
            p.write_text(json.dumps(x,ensure_ascii=False),encoding='utf-8')
            return run(label,['roles-greedy','--input',p,'--budget',4],code,status)

        variant('expansion_model_limit',lambda x:x['problems'][0].update(expected_submissions=20001),1,'draft')
        def unknown_volume(x):
            for q in x['problems']:q['expected_submissions']=None
            for m in x['machines']:m['allowed_roles']=[]
        variant('unknown_demand_no_hosts_is_not_proven_infeasible',unknown_volume,2,'needs_information')
        def cramped(x):
            for m in x['machines'][2:]:
                m['allowed_roles']=['compile','eval','special'];m['memory_bytes']=100;m['reserved_resources']['memory_bytes']=0
            for q in x['problems']:
                for c in q['costs'].values():
                    if c is not None:c['memory_bytes']=100
        variant('exhaustive_joint_RAM_infeasible',cramped,1,'infeasible')
        variant('unknown_cache_explicit_zero',lambda x:x['machines'][2].update(cache_bytes=None),0,'ready')
        def empty(x):
            for q in x['problems']:q.update(expected_submissions=0,artifacts=None)
        idle=variant('zero_load',empty,0,'ready')
        assert idle['estimated_metrics']['estimated_makespan_ms']==0 and all(not m['allocations'] for m in idle['machines'])
        for label,extra in [
            ('zero_budget',['--budget','0']),('fraction_budget',['--budget','1.5']),
            ('unknown_variant',['--variant','anneal']),('no_random_seed_flag',['--seed','7']),
            ('duplicate_input',['--input',fixture])]:
            run(label,['roles-greedy','--input',fixture,*extra],1,'invalid_input','role_planning_error')
        before=fixture.read_bytes()
        run('report_cannot_overwrite_input',['roles-greedy','--input',fixture,'--report',fixture],1,'invalid_input','role_planning_error')
        assert fixture.read_bytes()==before
        copy=d/'protected-input.json';copy.write_bytes(before);alias=d/'hardlink-report.json';alias.hardlink_to(copy)
        run('report_cannot_overwrite_hardlink_input',['roles-greedy','--input',copy,'--report',alias],1,'invalid_input','role_planning_error')
        assert copy.read_bytes()==before
        run('report_parent_absent',['roles-greedy','--input',fixture,'--report',d/'absent'/'report.json'],1,'invalid_input','role_planning_error')
    summary={'status':'PASSED','scope':'P3.2 role greedy only; no annealing or deployment','cli_scenarios':len(records),'schema_validation':bool(validator),'results':records}
    for path,data in [(args.output,summary),(args.sample_plan,sample),(args.sample_report,report)]:
        if path:path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f"P3.2 CLI scenarios passed: {len(records)}; generated plan re-evaluated by P2/P3.1")


if __name__=='__main__':
    main()
