"""Candidate-side job discovery; not an employer screening system."""
import re
from collections import Counter
from math import sqrt


def tokens(text):
    return Counter(re.findall(r'[a-z0-9+#]+', text.lower()))


def cosine(a,b):
    a,b=tokens(a),tokens(b)
    den=sqrt(sum(v*v for v in a.values())*sum(v*v for v in b.values()))
    return sum(v*b[k] for k,v in a.items())/den if den else 0.0


def evaluate(profile,job):
    checks=[]
    def check(name,want,actual,ok):
        if want is None: return
        state='unknown' if actual is None else ('pass' if ok else 'conflict')
        checks.append(dict(field=name,status=state,requested=want,evidence=actual))
    if profile.get('remote_only'):
        check('work mode','remote',None if job.get('mode')=='conditional_remote' else job.get('mode'),job.get('mode')=='remote')
    if profile.get('country') and job.get('mode') in ('remote','conditional_remote'):
        allowed=job.get('remote_countries')
        check('remote geography',profile['country'],allowed,allowed is not None and ('WORLDWIDE' in allowed or profile['country'].upper() in allowed))
    if profile.get('paid_only'):
        check('paid',True,job.get('paid'),job.get('paid') is True)
    year=profile.get('graduation_year'); years=job.get('graduation_years')
    if year is not None: check('graduation year',year,years,years is not None and year in years)
    start=profile.get('earliest_start'); actual=job.get('start_date')
    if start: check('start date',start,actual,actual is not None and actual>=start)
    exclude={s.lower() for s in profile.get('excluded_domains',[])}
    if exclude: check('excluded domain',sorted(exclude),job.get('domain'),str(job.get('domain','')).lower() not in exclude)
    skills={s.lower() for s in profile.get('skills',[])}
    required={s.lower() for s in job.get('skills',[])}
    matched=sorted(skills&required); missing=sorted(required-skills)
    query=' '.join([profile.get('intent',''),*sorted(skills)])
    similarity=cosine(query,job['title']+' '+job['description']+' '+' '.join(sorted(required)))
    overlap=len(matched)/len(required) if required else 0
    score=0.55*similarity+0.45*overlap
    statuses={c['status'] for c in checks}
    decision='excluded' if 'conflict' in statuses else ('verify' if 'unknown' in statuses else 'eligible')
    return dict(recommendable=decision=='eligible' and score>=0.15,id=job['id'],title=job['title'],description=job['description'],decision=decision,score=round(score,5),baseline=round(similarity,5),matched_skills=matched,missing_skills=missing,checks=checks)


def rank(profile,jobs):
    order={'eligible':0,'verify':1,'excluded':2}
    return sorted((evaluate(profile,j) for j in jobs),key=lambda r:(order[r['decision']],-r['score'],r['id']))
