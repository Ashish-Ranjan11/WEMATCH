import json
from pathlib import Path
import pytest
np = pytest.importorskip("numpy")
from semantic import retrieve, reciprocal_rank_fusion
from semantic_benchmark import run

class DeterministicTestEncoder:
    """Test double, NOT a trained model; exercises ranking and safety plumbing."""
    def encode(self, texts, **kwargs):
        return np.array([[len(t),sum(map(ord,t))%101,1] for t in texts],dtype=float)

ROOT=Path(__file__).resolve().parents[1]
fixture=json.loads((ROOT/'data/semantic_cases.json').read_text())

def test_rank_fusion():
    scores=reciprocal_rank_fusion([['a','b'],['b','a']]); assert scores['a']==scores['b']

def test_verified_hybrid_excludes_unknown_and_conflict():
    for case in fixture['queries']:
        methods=retrieve(case['profile'],fixture['jobs'],DeterministicTestEncoder())
        for name in ['lexical','semantic','hybrid']:
            assert len(methods[name])==len(fixture['jobs'])
        assert all(r['decision']=='eligible' for r in methods['verified_hybrid'])
        assert not any(r['id'].endswith('-unknown') for r in methods['verified_hybrid'])

def test_duplicate_ids():
    job=fixture['jobs'][0]
    with pytest.raises(ValueError,match='Duplicate'):
        retrieve(fixture['queries'][0]['profile'],[job,job],DeterministicTestEncoder())

def test_empty_corpus():
    assert all(not rows for rows in retrieve({},[],DeterministicTestEncoder()).values())

def test_benchmark_structure():
    result=run(DeterministicTestEncoder(),'TEST DOUBLE ONLY')
    assert result['queries']==8
    assert result['mean_metrics']['verified_hybrid']['conflicts']==0
    assert result['mean_metrics']['verified_hybrid']['unknown']==0
    assert len(result['per_query'])==32
