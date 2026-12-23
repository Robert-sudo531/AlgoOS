from pathlib import Path
from copy import deepcopy
from datetime import datetime,timezone
import hashlib,json,sys
from jsonschema import Draft202012Validator,ValidationError
# This file is copied into artifacts/verification/<run>/verify_contract.py.
ROOT=Path(__file__).resolve().parents[3] if Path(__file__).name=='verify_contract.py' else Path('/tmp/algoos_planning_p1/stage')
def unique_object(pairs):
 result={}
 for k,v in pairs:
  if k in result:raise ValueError('duplicate JSON key: '+k)
  result[k]=v
 return result
def nonfinite(value):raise ValueError('invalid JSON number: '+value)
def strict_load(text):return json.loads(text,object_pairs_hook=unique_object,parse_constant=nonfinite)
def read(rel):return strict_load((ROOT/rel).read_text())
input_schema=read('planning/schemas/role_input_v2.schema.json')
output_schema=read('planning/schemas/role_output_v2.schema.json')
for s in [input_schema,output_schema]:Draft202012Validator.check_schema(s)
iv=Draft202012Validator(input_schema);ov=Draft202012Validator(output_schema)
input_files=['role_input_complete.json','role_input_partial.json','role_input_multi_role.json']
inputs=[]
for f in input_files:
 data=read('planning/examples/'+f);iv.validate(data);inputs.append(data)
out=read('planning/examples/role_output_reference.json');ov.validate(out)
# These are checks on the supplied examples, not the P2 production validator.
for data in inputs:
 ids=[m['machine_id'] for m in data['machines']];assert len(ids)==len(set(ids))
 assert sum('control' in m['fixed_roles'] for m in data['machines'])==1
 assert sum('data' in m['fixed_roles'] for m in data['machines'])==1
 assert data['workload']['problem_count']==len(data['problems'])
assert inputs[1]['machines'][4]['memory_bytes'] is None
assert len([m for m in inputs[2]['machines'] if m['allowed_roles']])==2
machines={m['machine_id']:m for m in inputs[2]['machines']};seen=set();roles=set()
assert out['input_sha256']=='sha256:'+hashlib.sha256((ROOT/'planning/examples/role_input_multi_role.json').read_bytes()).hexdigest()
for m in out['machines']:
 src=machines[m['machine_id']];assert m['fixed_roles']==src['fixed_roles']
 allocations=m['allocations']
 assert src['reserved_resources']['cpu_cores']+sum(a['cpu_cores'] for a in allocations)<=src['cpu_cores']
 assert src['reserved_resources']['memory_bytes']+sum(a['memory_bytes'] for a in allocations)<=src['memory_bytes']
 assert sum(a['cache_bytes'] for a in allocations)<=src['cache_bytes']
 for a in allocations:
  assert a['role'] in src['allowed_roles']
  assert a['node_id'].startswith(a['role']+'-') and a['node_id'] not in seen
  seen.add(a['node_id']);roles.add(a['role'])
assert roles=={'compile','eval','special'}
negative=[]
def reject(name,data,validator):
 try:validator.validate(data)
 except ValidationError:negative.append(name);return
 raise AssertionError('should reject: '+name)
x=deepcopy(inputs[0]);x['version']=1;reject('旧输入版本',x,iv)
x=deepcopy(inputs[0]);x['assignments']=[];reject('输入夹带逐任务位置表',x,iv)
x=deepcopy(inputs[0]);x['machines'][2]['allowed_roles']=['control'];reject('基础职责进入搜索集合',x,iv)
x=deepcopy(inputs[0]);x['machines'][2]['cpu_cores']='4';reject('CPU类型错误',x,iv)
x=deepcopy(inputs[0]);x['machines'][2]['network']['bandwidth_mbps']=0;reject('带宽0冒充未知',x,iv)
x=deepcopy(inputs[0]);x['runtime_policy']='anneal';reject('退火写成运行时策略',x,iv)
x=deepcopy(out);x['version']=1;reject('旧输出版本',x,ov)
x=deepcopy(out);x['assignments']=[];reject('输出夹带逐测试点位置',x,ov)
x=deepcopy(out);x['machines'][2]['allocations'][0]['role']='data';reject('执行实例使用基础角色',x,ov)
x=deepcopy(out);x['status']='ready';x['estimated_metrics']={'estimated_makespan_ms':100,'estimated_download_bytes':0};reject('示例伪装成ready',x,ov)
x=deepcopy(out);x['status']='needs_information';reject('缺信息状态未列缺项',x,ov)
x=deepcopy(out);x['status']='infeasible';x['diagnostics']=[];reject('不可行状态未列原因',x,ov)
x=deepcopy(out);x['machines'][2]['allocations'][0]['cpu_cores']=0;reject('职责CPU预算为0',x,ov)
for name,raw in [('JSON重复键','{"version":2,"version":2}'),('JSON非有限数值','{"value":NaN}')]:
 try:strict_load(raw)
 except ValueError:negative.append(name)
 else:raise AssertionError('should reject: '+name)
summary={'schema_definitions':2,'valid_input_examples':3,'valid_reference_outputs':1,
 'negative_cases_rejected':len(negative),'negative_cases':negative,
 'reference_identity_and_budget_checks':'PASSED','runtime_parser_solver_deployment':'NOT_RUN',
 'status':'PASSED','executed_by':'AI','scope':'P1 contract and synthetic examples only'}
print(json.dumps(summary,ensure_ascii=False,indent=2))
if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
