import httpx
import pytest
from rag_pipeline import Pipeline
import cohere_client

class Collection:
    def get(self, where, include):
        assert where == {'allow_intern': True}
        return {'ids':['a:1','b:1'],'documents':['travel policy','orientation schedule'],'metadatas':[{'doc_id':'a','allow_intern':True},{'doc_id':'b','allow_intern':True}]}
    def query(self, query_embeddings, where, n_results, include):
        assert where == {'allow_intern': True}
        return {'ids':[['a:1','b:1']],'distances':[[0.1,0.2]]}

def test_rerank_timeout_fallback(monkeypatch):
    def timeout(operation, **kwargs):
        assert operation == 'rerank'
        assert kwargs['documents'] == ['travel policy','orientation schedule']
        raise httpx.ReadTimeout('simulated')
    monkeypatch.setattr(cohere_client,'call',timeout)
    p=Pipeline(collection=Collection(),embed=lambda texts:[[1.0]])
    trace={}
    rows=p.search('travel','intern',rerank=True,trace=trace)
    assert [r['chunk_id'] for r in rows] == ['a:1','b:1']
    assert all(r['allow_intern'] is True for r in rows)
    assert trace['rerank_attempted'] and trace['rerank_fallback'] and not trace['rerank_used']

def test_nontransient_error_not_hidden(monkeypatch):
    def fail(*args,**kwargs): raise ValueError('invalid configuration')
    monkeypatch.setattr(cohere_client,'call',fail)
    with pytest.raises(ValueError):
        Pipeline(collection=Collection(),embed=lambda texts:[[1.0]]).search('travel','intern',rerank=True)
