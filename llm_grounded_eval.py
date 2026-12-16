"""Same frozen evaluation, with only the facts adapter changed; preserves baseline."""
import argparse,json
from pathlib import Path
import llm_evaluation as ev
import grounded_facts as gf

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--model',default='qwen2.5:3b');parser.add_argument('--baseline',type=Path,required=True);parser.add_argument('--output',type=Path,default=Path('data/llm_eval_grounded.json'));args=parser.parse_args()
    baseline=json.loads(args.baseline.read_text()); traces={}
    import hashlib
    if baseline['dataset_sha256']!=hashlib.sha256(ev.DATA.read_bytes()).hexdigest() or baseline['model']!=args.model or baseline['provider']!='ollama' or baseline['status']!='completed':raise SystemExit('Baseline must use the same dataset, model, and live provider.')
    if args.baseline.resolve()==args.output.resolve():raise SystemExit('Refusing to overwrite baseline.')
    def infer(c,provider):
        if c['task']!='facts':return ev.infer(c,provider)
        traces[c['id']]={};return gf.infer(c['text'],traces[c['id']])
    result=ev.run('ollama',args.model,inference=infer);result['variant']='source-span-facts-v1';result['traces']=traces
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('cases','traces')},indent=2))
    if result['status']!='completed':raise SystemExit(2)
    print('\nTask          valid before -> after   exact before -> after')
    for task,old in baseline['metrics']['by_task'].items():
        new=result['metrics']['by_task'][task];print(f"{task:12} {old['valid']:2} -> {new['valid']:2}               {old['exact']:2} -> {new['exact']:2}")
    print('Report:',args.output)
if __name__=='__main__':main()
