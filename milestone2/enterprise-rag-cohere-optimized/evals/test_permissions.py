import json
from rag_pipeline import Pipeline,ROOT,chunks
from qa_engine import ask,REFUSAL

def test_unknown_role(tmp_path):
    p=Pipeline(collection=object()); out=ask('Q3 revenue','unknown',p,trace_dir=tmp_path); assert out['answer']==REFUSAL and not out['citations']

def test_dataset():
    m=json.loads((ROOT/'documents/access_manifest.json').read_text()); assert len(m)>=30; assert len({v['department'] for v in m.values()})>=4
    for path,v in m.items(): assert list(chunks(ROOT/'documents'/path,v['title']))

def test_retrieval_filters():
    class Collection:
        def get(self,where,include):
            assert where=={'allow_intern':True}; return {'ids':['a'],'documents':['Holiday policy: 12 days'],'metadatas':[{'allow_intern':True,'doc_id':'hr_holiday','title':'Holiday'}]}
        def query(self,**kw):
            assert kw['where']=={'allow_intern':True}; return {'ids':[['a']],'distances':[[0.1]]}
    p=Pipeline(collection=Collection(),embed=lambda _: [[1.]])
    assert [r['doc_id'] for r in p.search('revenue','intern')]==['hr_holiday']
