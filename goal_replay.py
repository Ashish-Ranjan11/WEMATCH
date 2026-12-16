from goal_recovery import Document,GoalBatch,audit
from pathlib import Path
import json
GOALS=['quantization','gpu_inference','distributed_training','computer_vision']
def d(i,title,quotes,shown=False,origin='transcript'):return Document(id=i,title=title,excerpts=quotes,origin=origin,delivered=shown)
TRANSCRIPT=[
 d('thrivia','Thrivia — Founding Software Engineering Internship',['Build, test, and ship full-stack features end-to-end on our web application.'],True),
 d('vaiu-dev','vaiu.ai — Software Developer Intern',['Develop and maintain voice agent applications using modern web technologies.'],True),
 d('bidovate','Bidovate — Full Stack Engineering Intern',['Develop design systems and work with AWS infrastructure.'],True),
 d('incubyte','Incubyte — Full Stack Developer',['Build and release features in small, frequent releases across front end, back end, and DevOps pipelines.'],True),
 d('alchemyst','Alchemyst AI — Full Stack AI Engineer',['Integrate with internal APIs, agent systems, and data pipelines.'],True),
 d('vaiu-ai','vaiu.ai — earlier AI Engineer role',['Optimize models for inference efficiency and production deployment','Knowledge of training pipelines, distributed training','quantization']),
]
SYNTHETIC=[
 d('s1','Platform Engineering Intern',['Build GPU inference services using TensorRT.'],False,'synthetic'),
 d('s2','Systems Intern',['Implement distributed training on multi-GPU clusters.'],False,'synthetic'),
 d('s3','AI Intern',['Build React dashboards.'],True,'synthetic'),
 d('s4','Software Intern',['Experience with computer vision is preferred.'],False,'synthetic'),
 d('s5','Model Intern',['Develop computer vision models.','No computer vision work will be assigned.'],False,'synthetic'),
 d('s6','Performance Intern',['Optimize model quantization for production.'],False,'synthetic'),
]
def run():return {'transcript':audit(GoalBatch(goals=GOALS,documents=TRANSCRIPT)),'synthetic':audit(GoalBatch(goals=GOALS,documents=SYNTHETIC)),'provenance':'Quoted responsibility excerpts supplied in user conversation, not independently verified source listings. Older vaiu.ai is a separate opportunity; do not treat as eligible.'}
if __name__=='__main__':
 result=run();Path('data/goal_replay_results.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v['counts'] for k,v in result.items() if isinstance(v,dict)},indent=2))

def counterfactual():
    from delivery_demo import Controls,run as delivery
    base=Controls(); initial=delivery(base)['after']; before={r['match_id']:r['action'] for r in initial['audit']};out=[]
    for field,value in [('research_floor',8000),('software_floor',15000)]:
        control=base.model_copy(update={field:value}); result=delivery(control)['after']; after={r['match_id']:r['action'] for r in result['audit']}
        out.append({'changed_field':field,'from':getattr(base,field),'to':value,'counts':result['counts'],'newly_sendable':[k for k in after if after[k]=='send' and before[k]!='send'],'changes':[{'id':k,'before':before[k],'after':after[k]} for k in before if before[k]!=after[k]]})
    return {'scope':'Independent one-at-a-time what-if simulations in disposable SQLite databases with identical six synthetic host picks. No market counts or real policy edits. Role relevance and all other configured rules remain unchanged.','baseline':initial['counts'],'alternatives':out}
