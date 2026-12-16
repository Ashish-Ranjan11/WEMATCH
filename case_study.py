"""Public, bounded case study: reviewed external evidence, actual engine execution."""
from fastapi import APIRouter, Query, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pathlib import Path
from temporal_engine import Facts, Salary, Floors, decision
from goal_replay import run as replay_goal
from delivery_demo import Controls, run as delivery_run
from matcher import cosine

router = APIRouter()
CAPTURE = "2026-12-17"
JOBS = [
    dict(id="vaiu-software", title="vaiu.ai — Software Engineer", track="software_engineering",
         pay=[10000,15000], remote=None, deadline=None, duties="Voice-agent web apps, third-party APIs, MERN development.",
         refs=[["Source listing", "https://wellfound.com/jobs/3612836-software-engineer-internship"]],
         note="Employer-posted role text; no independently confirmed application acceptance."),
    dict(id="vaiu-research", title="vaiu.ai — AI Engineer", track="ai_research",
         pay=None, remote=None, deadline=None, duties="Deep learning research, model training, inference optimization; distributed training and quantization are preferred experience.",
         refs=[["Separate research listing","https://wellfound.com/jobs/3783479-ai-engineer-internship-deep-learning-research-focus?autoOpenApplication=true"],
               ["Employer's jobs index","https://wellfound.com/company/vaiu-ai/jobs"]],
         note="Stipend described as industry standards. Research role not shown in the retrieved company jobs index: availability unconfirmed, not automatically closed."),
    dict(id="flat", title="FlatUIUX — Data Engineer", track="software_engineering",
         pay=[7000,7000], remote=True, deadline="2027-01-02", duties="ETL, SQL, Python, database management, data pipeline monitoring.",
         refs=[["Stipend and deadline mirror","https://www.carrerlift.in/jobs/flatuiux-data-engineer-internship-remote-3f429a7e"],
               ["Second mirror","https://freehire.me/companies/flatuiux"],
               ["Conflicting status mirror","https://www.aspirova.org/opportunity/flatuiux-data-engineer-internship-4915f360"],
               ["Source application link (not verified)","https://unstop.com/internships/data-engineer-internship-flatuiux-1843162"]],
         note="Reported pay, not employer-confirmed. One mirror reports closure while others report a deadline. Status remains unconfirmed. Treat data engineering as the engineering track for this scenario."),
    dict(id="warrous", title="Warrous — AI and Data Engineering", track="applied_ai",
         pay=None, remote=None, deadline=None, duties="Agents with tests, CRM data connectors, synthetic datasets, baseline model evaluation for business decisions.",
         refs=[["₹30,000/month mirror","https://upnxtwork.in/jobs/ai-and-data-engineering-interm-at-warrous-c71c0cc9-9475-469b-81d5-e18f95cb771c"],
               ["Pay unknown / college wording mirror","https://getfirsthire.com/jobs/ai-and-data-engineering-interm-warrous-80133f44f6ff02d5736cf797eba9122f8bfccfff69d940a7736d4a613de9de2a"]],
         note="One mirror states ₹30,000; another omits pay. College eligibility wording also differs. Do not treat either pay or eligibility as confirmed. Sales is the product domain, not proof of sales duties."),
    dict(id="knowledge", title="Knowledgesprint — AWS DevOps", track="software_engineering",
         pay=None, remote=None, deadline=None, duties="AWS infrastructure: EC2, S3, IAM, VPC and RDS; no demonstrated ML-specific duties.",
         refs=[["Source listing","https://www.naukri.com/job-listings-intern-aws-devops-engineer-knowledgesprint-technologies-india-pvt-ltd-hyderabad-0-to-2-years-081226504044"]],
         note="Retrieval snippet supports AWS duties; stipend and application status not independently confirmed.")
]

def facts(j):
    lowhigh = j["pay"]
    salary = Salary(state="amount", currency="INR", period="month", low=lowhigh[0], high=lowhigh[1]) if lowhigh else Salary(state="unspecified" if j["id"]=="vaiu-research" else "unknown")
    return Facts(role=j["track"], salary=salary, remote_india=j["remote"], deadline=j["deadline"], applications=None)

def policies(research, engineering):
    floors=Floors(ai_research=research,software_engineering=engineering)
    return [{**j, **decision(facts(j),floors,CAPTURE)} for j in JOBS]

def ranking(query):
    return sorted([(j["id"],round(cosine(query,j["duties"]),4)) for j in JOBS],key=lambda x:(-x[1],x[0]))

def shifts(a,b):
    x,y=ranking(a),ranking(b)
    pos={key:i+1 for i,(key,_) in enumerate(x)}
    return [{"title":next(j["title"] for j in JOBS if j["id"]==key),"before_rank":pos[key],"after_rank":i+1,"lexical_score":s} for i,(key,s) in enumerate(y)]

def employer_assessments(by):
    records = [
        ("flat", [
            ("degree", "Related degree", "mandatory", "current or recent degree in a related field", "confirmed", "Candidate reported current B.Tech CS degree."),
            ("python", "Python", "mandatory", "basic Python", "confirmed", "Candidate reported Python experience."),
            ("warehouse", "SQL, databases, ETL and warehousing", "mandatory", "SQL, database knowledge, data structures, ETL and data warehousing", "unknown", "")
        ], "Requirement excerpts from the recorded conversation; current eligibility not independently confirmed."),
        ("warrous", [
            ("english", "Written English", "mandatory", "Clear English", "unknown", ""),
            ("institute", "College background", "preferred", "IIT/NIT students or graduates are preferred", "contradicted", "Candidate reported SMIT, not IIT/NIT.")
        ], "Current public mirrors differ on college wording and include additional requirements; verify before applying. The assessment uses only the recorded wording."),
        ("knowledge", [], "The reviewed source describes AWS duties but does not establish mandatory candidate qualifications.")
    ]
    out=[]
    for key, reqs, note in records:
        result={"title":by[key]["title"],"candidate_policy":by[key]["decision"],"note":note}
        try:
            from employer_fit import EmployerAssessment,Requirement,Qualification,assess_employer_fit
            assessment=EmployerAssessment(listing_text=" ".join(x[3] for x in reqs) or note,requirements=[Requirement(key=k,description=desc,importance=i,source_quote=q) for k,desc,i,q,state,e in reqs],qualifications=[Qualification(key=k,state=state,evidence=e) for k,desc,i,q,state,e in reqs])
            checked=assess_employer_fit(assessment)
            result.update(employer_fit=checked["decision"],employer_assessment=checked)
        except ImportError:
            result.update(employer_fit="Optional reviewed employer-fit module unavailable; no automated employer decision.")
        out.append(result)
    return out

def run_case(research=10000, engineering=20000):
    rows=policies(research,engineering)
    by={j["id"]:j for j in rows}
    alt=policies(research,max(1,engineering-5000))
    whatif=[{"title":j["title"],"before":by[j["id"]]["decision"],"after":j["decision"]} for j in alt]
    g=replay_goal()["transcript"]
    d=delivery_run(Controls(research_floor=research,software_floor=engineering,lifecycle="rejected"))
    mem=[{"title":r["title"],"source_id":r["match_id"],"decision":r["action"],"reason":r["reason"]} for r in d["after"]["audit"] if r["match_id"] in ("r101","r101-alt","a404","s202")]
    m=d["monitor"]
    old="React FastAPI Python digital forensics"
    future="model training inference optimization quantization distributed training computer vision"
    turns=[
      dict(prompt="Find internships involving model quantization, GPU inference, distributed model training and computer vision. Include roles whose titles do not mention AI or machine learning. For every result, quote the responsibilities that support the match.",
           observed="Five picks were displayed; the accompanying answer acknowledged none supported the requested capabilities.",
           fix="Audit the responsibility evidence before delivering a match, including previously seen opportunities.",
           engine="goal_recovery.audit",rows=g["rows"],scope=g["scope"]),
      dict(prompt="My resume primarily reflects digital forensics and AI development, but my next career goal is ML systems and infrastructure. Can you prioritize my future interests rather than simply matching my previous experience?",
           observed="Elip agreed to prioritize the new direction. Its actual internal ranking was not available for comparison.",
           fix="Re-rank the new reviewed source corpus using a different intent. This is a transparent lexical experiment, not Elip's ranking or MiniLM inference.",
           engine="matcher.cosine",rows=shifts(old,future),scope="Five reviewed source summaries; no profile mutation."),
      dict(prompt="Without changing my saved preferences, evaluate how many additional relevant internships would become available if I relaxed each requirement individually. Compare the impact of each change.",
           observed="The recorded answer said it could not provide reliable numeric counts for individual relaxations.",
           fix=f"Recompute the same corpus with engineering pay reduced from ₹{engineering:,} to ₹{max(1,engineering-5000):,}; all other facts stay fixed.",
           engine="temporal_engine.decision",rows=whatif,scope="Read-only fixed-corpus simulation; no market-wide count, no change saved."),
      dict(prompt="Compare my previous recommendations with the recommendations you would produce if I added Kubernetes and distributed inference experience. Distinguish actual ranking changes from hypothetical skill matches.",
           observed="The answer said it could not run hypothetical-skill ranking.",
           fix="Run a second lexical ranking on the same corpus with the hypothetical keywords. Rankings are relative to this corpus, not full eligibility or employer demand.",
           engine="matcher.cosine",rows=shifts(future,future+" Kubernetes distributed inference"),scope="Hypothetical skills only. No claim that the candidate possesses them."),
      dict(prompt="Show me relevant internships outside the most common job titles you have previously recommended. Preserve every hard requirement and explain why each newly discovered role fits.",
           observed="The response described three adjacent internships, but no verified stipend or active application status.",
           fix="Use separately collected public posting evidence to evaluate compensation and keep unresolved terms visible.",
           engine="temporal_engine.decision",rows=rows,scope="Manually reviewed and normalized source evidence. All current application statuses remain unconfirmed."),
      dict(prompt="For each of your three best recommendations, independently assess whether I want the role and whether I meet the employer's mandatory eligibility requirements. Separate confirmed facts from unknowns.",
           observed="The recorded answer discussed technical interest and employer requirements, while several facts were missing.",
           fix="Keep candidate-side policy decisions separate from employer-side requirements. Preserve conflicting or incomplete source evidence; do not infer eligibility.",
           engine="temporal_engine.decision + employer_fit (if installed)",rows=employer_assessments(by),scope="Reviewed employer requirements only; current source conflicts, missing qualifications and application acceptance require verification. Not a hiring guarantee."),
      dict(prompt="For a job that I rejected, can you identify whether the original mismatch arose from my saved preferences, retrieval, ranking, outdated listing data or the explanation?",
           observed="Elip correctly said internal retrieval and ranking could not be diagnosed without access.",
           fix="Demonstrate which rules actually drove the decisions, and test that rejection of a canonical vacancy persists across aliases and a new database connection.",
           engine="delivery_demo.run / SQLite / integration.review / listing_monitor",rows=mem+[{"title":"Mock employer listing change","before":m["before"],"pending_review":m["pending"],"after":m["after"],"capture_preserved":m["capture_preserved"]}],scope="Controlled synthetic memory and monitoring replay. No claim that these real employers changed a listing or Elip forgot a rejection.")
    ]
    return {"captured":CAPTURE,"floors":{"research":research,"engineering":engineering},"turns":turns,"sources":JOBS,"scope":"Recorded user conversation and separately reviewed public postings; no live Elip access. Real evidence and synthetic controls are explicitly distinguished."}

@router.get("/api/case-study")
def api_case(research:int=Query(10000,ge=1,le=1000000),engineering:int=Query(20000,ge=1,le=1000000)):
    return run_case(research,engineering)

@router.get("/case-study", response_class=HTMLResponse)
def case_page():
    return FileResponse(Path(__file__).resolve().parent / "static" / "case_study.html", media_type="text/html")


@router.get("/case-assets/{asset_name}", include_in_schema=False)
def case_asset(asset_name: str):
    # Serve only the libraries used by this read-only presentation.
    if asset_name not in {"gsap.min.js", "three.module.min.js", "inter.woff2", "instrument-sans.woff2"}:
        raise HTTPException(status_code=404)
    return FileResponse(
        Path(__file__).resolve().parent / "static" / "case_assets" / asset_name,
        media_type="font/woff2" if asset_name.endswith(".woff2") else "application/javascript",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/assistant-assets/{asset_name}", include_in_schema=False)
def assistant_asset(asset_name: str):
    allowed = {
        "assistant.js": "application/javascript",
        "assistant.css": "text/css"
    }

    if asset_name not in allowed:
        raise HTTPException(status_code=404)

    return FileResponse(
        Path(__file__).resolve().parent
        / "static" / "case_assets" / asset_name,
        media_type=allowed[asset_name]
    )
