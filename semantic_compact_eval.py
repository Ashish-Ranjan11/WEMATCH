"""Compare the three semantic tasks with the frozen original live baseline."""
import argparse, hashlib, json
from pathlib import Path
import llm_evaluation as ev
from policy_engine import Policy
from semantic_compact import duties, feedback, policy

def main():
    p=argparse.ArgumentParser(); p.add_argument('--baseline',type=Path,required=True);p.add_argument('--model',default='qwen2.5:3b');p.add_argument('--output',type=Path,default=Path('data/llm_eval_compact.json'));a=p.parse_args()
    old=json.loads(a.baseline.read_text())
    if a.baseline.resolve()==a.output.resolve():p.error('Do not overwrite baseline')
    if old['dataset_sha256']!=hashlib.sha256(ev.DATA.read_bytes()).hexdigest() or old.get('model')!=a.model or old.get('provider')!='ollama' or old.get('status')!='completed':p.error('Use matching completed live baseline')
    original_data=ev.DATA
    # Reuse unchanged evaluator; select only the three semantic tasks without modifying the frozen dataset.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        dataset=json.loads(original_data.read_text()); dataset['cases']=[c for c in dataset['cases'] if c['task']!='facts']; ev.DATA=Path(d)/'semantic.json';ev.DATA.write_text(json.dumps(dataset))
        def infer(c,_):
            if c['task']=='duties':return duties(ev.listing(c))['proposal']
            if c['task']=='feedback':return feedback(c['text'],{}).model_dump()
            return policy(Policy(**c.get('before',{})),c['text']).model_dump()
        try: result=ev.run('ollama',a.model,inference=infer)
        finally: ev.DATA=original_data
    result['parent_dataset_sha256']=old['dataset_sha256'];result['variant']='compact-semantic-v1';result['scope']='24 semantic cases selected from original 32; development comparison, not independent.'
    a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='cases'},indent=2))
    if result['status']!='completed':raise SystemExit(2)
    for task in ('policy','duties','feedback'):
        b=old['metrics']['by_task'][task]; n=result['metrics']['by_task'][task]; print(f'{task}: valid {b["valid"]} -> {n["valid"]}; exact {b["exact"]} -> {n["exact"]}')
    print('Report:',a.output)
if __name__=='__main__':main()
