"""P3.3 CLI, schema, reproducibility and synthetic comparison matrix."""
import argparse
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--binary',type=Path,required=True)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[3])
    parser.add_argument('--schema-check',action='store_true',help='requires project dependency jsonschema')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--sample-plan',type=Path)
    parser.add_argument('--sample-report',type=Path)
    parser.add_argument('--matrix-dir',type=Path)
    args=parser.parse_args()
    binary=str(args.binary.resolve());root=args.root.resolve();base=root/'planning/examples'
    fixture=base/'role_input_evaluation.json';records=[];validator=None
    if args.schema_check:
        from jsonschema import Draft202012Validator
        schema=json.loads((root/'planning/schemas/role_output_v2.schema.json').read_text())
        Draft202012Validator.check_schema(schema);validator=Draft202012Validator(schema)

    def execute(command,code):
        p=subprocess.run([binary,*map(str,command)],capture_output=True,text=True,timeout=120)
        assert p.returncode==code,(command,p.returncode,p.stdout,p.stderr)
        return json.loads(p.stdout)

    def check_plan(p,status):
        assert p['kind']=='role_deployment_plan' and p['status']==status
        assert p['algorithm']=='anneal' and p['variant']=='role_sa' and p['example_only'] is False
        assert 'assignments' not in p
        if status!='ready':assert p['estimated_metrics'] is None
        if validator:validator.validate(p)

    def run(label,command,code=0,status='ready',kind='role_deployment_plan'):
        x=execute(command,code)
        assert x['kind']==kind and x['status']==status,(label,x)
        if kind=='role_deployment_plan':check_plan(x,status)
        records.append({'label':label,'exit_code':code,'kind':kind,'status':status})
        return x

    def compare(report,plan):
        assert report['kind']=='role_anneal_comparison' and report['status']=='ready'
        assert report['deployment_executed'] is False
        assert report['anneal_metrics']['estimated_makespan_ms']<=report['greedy_metrics']['estimated_makespan_ms']
        assert report['actual_iterations']<=report['requested_iterations']
        assert report['anneal_evaluations']<=report['actual_iterations']
        assert report['proposal_attempts']==report['rejected_generation']+report['anneal_evaluations']
        assert report['proposal_attempts']<=16*report['actual_iterations']
        assert report['total_evaluations']==report['greedy_evaluations']+report['anneal_evaluations']
        assert report['accepted_worse']<=report['accepted']<=report['anneal_evaluations']
        assert report['plan']==plan and plan['iterations']==report['actual_iterations']
        for k in ['estimated_makespan_ms','estimated_download_bytes']:
            assert plan['estimated_metrics'][k]==report['anneal_metrics'][k]

    with tempfile.TemporaryDirectory(prefix='algoos-p33-cli-') as d:
        d=Path(d);report_file=d/'comparison.json'
        command=['roles-anneal','--input',fixture,'--report',report_file,'--trace']
        sample=run('default_200_steps',command)
        report=json.loads(report_file.read_text());compare(report,sample)
        assert sample['seed']==7 and report['actual_iterations']==200 and len(report['steps'])==200
        assert sample['input_sha256']=='sha256:'+hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert sample==run('fixed_seed_repeat',command)
        assert report==json.loads(report_file.read_text())
        quiet=run('trace_does_not_change_search',command[:-1])
        quiet_report=json.loads(report_file.read_text())
        assert quiet==sample and quiet_report['search_sha256']==report['search_sha256'] and 'steps' not in quiet_report
        p=d/'deployment_plan.json';p.write_text(json.dumps(sample,ensure_ascii=False),encoding='utf-8')
        run('P2_independent_resource_check',['inspect','--input',fixture,'--plan',p],status='model_ready',kind='role_model_inspection')
        independent=run('P31_independent_prediction',['evaluate','--input',fixture,'--plan',p],status='evaluated',kind='role_plan_evaluation')
        assert independent['estimated_metrics']==report['anneal_metrics']|{'local_object_bytes':independent['estimated_metrics']['local_object_bytes']}
        assert independent['configuration_sha256']==report['configuration_sha256']
        for label,extra in [('different_seed',['--seed',42,'--iterations',40]),('one_eval_greedy_baseline',['--greedy-budget',1,'--iterations',20]),('network_greedy_baseline',['--greedy-variant','network_first','--iterations',10])]:
            x=run(label,['roles-anneal','--input',fixture,'--report',report_file,*extra]);r=json.loads(report_file.read_text());compare(r,x)
        zero=run('zero_iterations_max_seed',['roles-anneal','--input',fixture,'--seed',4294967295,'--iterations',0,'--report',report_file])
        z=json.loads(report_file.read_text());compare(z,zero)
        assert zero['seed']==4294967295 and z['actual_iterations']==z['anneal_evaluations']==0
        assert z['configuration_sha256']==z['greedy_configuration_sha256'] and z['stop_reason']=='zero_iterations'
        run('missing_information',['roles-anneal','--input',base/'role_input_partial.json'],2,'needs_information')
        run('missing_artifact_sizes',['roles-anneal','--input',base/'role_input_multi_role.json'],2,'needs_information')
        original=json.loads(fixture.read_text())

        def variant(label,change,code,status):
            x=deepcopy(original);change(x);p=d/(label+'.json');p.write_text(json.dumps(x,ensure_ascii=False),encoding='utf-8')
            return run(label,['roles-anneal','--input',p,'--iterations',10],code,status)
        variant('operation_model_cap',lambda x:x['problems'][0].update(expected_submissions=20001),1,'draft')
        def no_hosts(x):
            for m in x['machines']:m['allowed_roles']=[]
        variant('known_positive_demand_no_hosts',no_hosts,1,'infeasible')
        def uncertain(x):
            no_hosts(x)
            for q in x['problems']:q['expected_submissions']=None
        variant('unknown_demand_no_hosts',uncertain,2,'needs_information')
        def idle(x):
            for q in x['problems']:q.update(expected_submissions=0,artifacts=None)
        empty=variant('zero_demand',idle,0,'ready');assert empty['iterations']==0 and empty['estimated_metrics']['estimated_makespan_ms']==0
        variant('unknown_cache_capacity',lambda x:x['machines'][2].update(cache_bytes=None),0,'ready')
        for label,extra in [
            ('negative_seed',['--seed','-1']),('seed_overflow',['--seed','4294967296']),
            ('fractional_seed',['--seed','1.5']),('iterations_over_limit',['--iterations','5001']),
            ('invalid_iterations',['--iterations','2x']),('zero_greedy_budget',['--greedy-budget','0']),
            ('bad_greedy_variant',['--greedy-variant','role_sa']),('duplicate_seed',['--seed','1','--seed','2']),
            ('trace_without_report',['--trace']),('unknown_option',['--tasks','1'])]:
            run(label,['roles-anneal','--input',fixture,*extra],1,'invalid_input','role_planning_error')
        before=fixture.read_bytes()
        run('protect_input',['roles-anneal','--input',fixture,'--report',fixture],1,'invalid_input','role_planning_error')
        assert fixture.read_bytes()==before
        copy=d/'input.json';copy.write_bytes(before);alias=d/'report-link.json';alias.hardlink_to(copy)
        run('protect_hardlinked_input',['roles-anneal','--input',copy,'--report',alias],1,'invalid_input','role_planning_error');assert copy.read_bytes()==before

    matrix_summary=None
    if args.matrix_dir:
        out=args.matrix_dir;inputs=out/'inputs';inputs.mkdir(parents=True,exist_ok=True)
        scenarios={}
        first=inputs/'two_host_mixed.json';shutil.copyfile(fixture,first);scenarios['two_host_mixed']=first
        tradeoff=deepcopy(original);tradeoff['description']='P3.3合成算力/网络异构对照，非实际性能测量。';tradeoff['problems']=tradeoff['problems'][:1];tradeoff['workload']['problem_count']=1
        tradeoff['problems'][0].update(expected_submissions=6,test_case_count=3)
        for m in tradeoff['machines'][2:]:m['allowed_roles']=['compile','eval']
        tradeoff['machines'][2].update(cpu_cores=8,cpu_score=3);tradeoff['machines'][2]['network']['bandwidth_mbps']=20
        tradeoff['machines'][3]['network']['bandwidth_mbps']=1000
        shared=deepcopy(original);shared['description']='P3.3合成单机多角色及均匀到达对照，非真实部署。';shared['machines'][2].update(cpu_cores=4,memory_bytes=1073741824,allowed_roles=['compile','eval','special']);shared['machines'][3]['allowed_roles']=[]
        shared['workload'].update(arrival_pattern='uniform',window_ms=2000)
        for q,n in zip(shared['problems'],[6,3]):q.update(expected_submissions=n,test_case_count=3)
        for name,x in [('cpu_network_tradeoff',tradeoff),('shared_host_uniform',shared)]:
            p=inputs/(name+'.json');p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');scenarios[name]=p
        rows=[];runs=[];baselines={}
        with tempfile.TemporaryDirectory(prefix='algoos-p33-matrix-') as d:
            d=Path(d)
            for name,p in scenarios.items():
                for seed in [7,42,2026]:
                    f=d/'report.json';start=time.perf_counter()
                    plan=execute(['roles-anneal','--input',p,'--seed',seed,'--iterations',80,'--greedy-budget',8,'--report',f],0)
                    elapsed=(time.perf_counter()-start)*1000;r=json.loads(f.read_text());check_plan(plan,'ready');compare(r,plan)
                    before=(r['greedy_metrics'],r['greedy_configuration_sha256'])
                    if name in baselines:assert before==baselines[name]
                    else:baselines[name]=before
                    planfile=d/'plan.json';planfile.write_text(json.dumps(plan,ensure_ascii=False),encoding='utf-8')
                    assert execute(['inspect','--input',p,'--plan',planfile],0)['status']=='model_ready'
                    evaluated=execute(['evaluate','--input',p,'--plan',planfile],0)
                    for k in ['estimated_makespan_ms','estimated_download_bytes','estimated_upload_bytes']:
                        assert evaluated['estimated_metrics'][k]==r['anneal_metrics'][k]
                    initial=r['greedy_metrics']['estimated_makespan_ms'];final=r['anneal_metrics']['estimated_makespan_ms']
                    row={'scenario':name,'seed':seed,'iterations_budget':80,'actual_iterations':r['actual_iterations'],
                         'greedy_ms':initial,'anneal_ms':final,'improvement_pct':100*(initial-final)/initial if initial else 0,
                         'greedy_download_bytes':r['greedy_metrics']['estimated_download_bytes'],'anneal_download_bytes':r['anneal_metrics']['estimated_download_bytes'],
                         'greedy_evaluations':r['greedy_evaluations'],'anneal_evaluations':r['anneal_evaluations'],
                         'accepted_worse':r['accepted_worse'],'unique_configurations':r['unique_evaluated_configurations'],
                         'cli_elapsed_ms':round(elapsed,3),'input_sha256':plan['input_sha256'],'configuration_sha256':r['configuration_sha256'],'search_sha256':r['search_sha256']}
                    rows.append(row);runs.append({'scenario':name,'input_snapshot':'inputs/'+p.name,'seed':seed,'plan':plan,'report':r})
        with (out/'comparison.csv').open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        matrix_summary={'scope':'synthetic offline model only; added SA search cost shown separately','scenarios':3,'seeds':[7,42,2026],'runs':len(rows),
                        'independent_plan_checks':len(rows),'worsened_runs':sum(x['anneal_ms']>x['greedy_ms'] for x in rows),
                        'improved_runs':sum(x['greedy_ms']-x['anneal_ms']>1e-6 for x in rows),'tied_runs':sum(abs(x['greedy_ms']-x['anneal_ms'])<=1e-6 for x in rows),
                        'cli_elapsed_scope':'startup + greedy initialization + SA + serialization; not judge runtime or a statistical performance benchmark'}
        (out/'matrix_runs.json').write_text(json.dumps(runs,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (out/'matrix_summary.json').write_text(json.dumps(matrix_summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    result={'status':'PASSED','scope':'P3.3 simulated annealing only; no deployment','cli_scenarios':len(records),'schema_validation':bool(validator),'matrix':matrix_summary,'results':records}
    for path,x in [(args.output,result),(args.sample_plan,sample),(args.sample_report,report)]:
        if path:path.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f"P3.3 CLI scenarios passed: {len(records)}; fixed-seed trace and serialized-plan prediction reproduced")
    if matrix_summary:print(json.dumps(matrix_summary,ensure_ascii=False))


if __name__=='__main__':
    main()
