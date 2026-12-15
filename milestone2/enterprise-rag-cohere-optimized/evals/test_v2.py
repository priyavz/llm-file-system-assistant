from qa_engine import ask,REFUSAL
class Stub:
    def search(self,*args,**kwargs):
        return [dict(text='Meals cost $75. Travel is approved.',doc_id='a',title='Policy',chunk_id='a:1')]
def test_batch(tmp_path):
    calls=[]
    def generate(system,payload):
        calls.append(payload)
        if len(calls)==1: return {'claims':[dict(ref=1,text='Meals cost $75.',quote='Meals cost $75.'),dict(ref=1,text='Travel is approved.',quote='Travel is approved.')]}
        return {'supported':[True,True]}
    out=ask('policy','employee',Stub(),generate=generate,trace_dir=tmp_path)
    assert out['grounded'] and len(calls)==2 and len(out['citations'])==2
def test_batch_denial(tmp_path):
    def generate(system,payload):
        if 'evidence' in payload: return {'claims':[dict(ref=1,text='Meals cost $75.',quote='Meals cost $75.')]}
        return {'supported':[False]}
    assert ask('policy','employee',Stub(),generate=generate,trace_dir=tmp_path)['answer']==REFUSAL
