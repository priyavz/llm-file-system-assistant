"""Trusted offline ingestion and role-filtered retrieval."""
import argparse, json, os, re, time, hashlib
from pathlib import Path
from dotenv import load_dotenv
from fs_tools import _safe_path, list_files, read_file
load_dotenv()
ROOT=Path(__file__).parent
ROLES=('intern','employee','finance','executive')
def tokens(s):
    from nltk.stem import SnowballStemmer
    stem=SnowballStemmer('english').stem
    stop=set('a an the is are was were what when how who which of to for in on at by with can do does be and or'.split())
    s=re.sub(r'\bdaily\b','day',s.lower())
    return [stem(w) for w in re.findall(r'\w+',s) if w not in stop]
def blocks(path):
    p=_safe_path(str(path)); ext=p.suffix.lower()
    if ext=='.docx':
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        d=Document(p)
        for el in d.element.body:
            if el.tag.endswith('}p'):
                a=Paragraph(el,d); style=a.style.name; m=re.match(r'Heading (\d+)',style)
                yield (int(m[1]) if m else 1 if style=='Title' else 0,a.text,0)
            elif el.tag.endswith('}tbl'):
                yield (0,'\n'.join(' | '.join(c.text for c in row.cells) for row in Table(el,d).rows),0)
    elif ext=='.pdf':
        import pymupdf as fitz
        with fitz.open(p) as d:
            for page in d:
                tables=page.find_tables().tables
                for b in page.get_text('dict')['blocks']:
                    if 'lines' not in b: continue
                    for line in b['lines']:
                        if any(fitz.Rect(t.bbox).intersects(fitz.Rect(line['bbox'])) for t in tables): continue
                        spans=line['spans']; text=''.join(s['text'] for s in spans)
                        size=max((s['size'] for s in spans),default=0)
                        yield (1 if size>=17 else 2 if size>=13 else 0,text,page.number+1)
                for t in tables: yield (0,'\n'.join(' | '.join(c or '' for c in row) for row in t.extract()),page.number+1)
    else:
        result=read_file(str(p))
        if not result['success']: raise ValueError(result['error'])
        for line in result['content'].splitlines():
            m=re.match(r'^(#{1,6})\s+(.+)',line)
            yield (len(m[1]),m[2],0) if m else (0,line,0)
def chunks(path,title,mode='structure'):
    if mode=='fixed':
        text=read_file(str(path))
        if not text['success']: raise ValueError(text['error'])
        words=text['content'].split()
        for i in range(0,len(words),40): yield title,' '.join(words[i:i+40]),0
        return
    headings=[]; body=[]; page=0
    for level,text,p in blocks(path):
        if level:
            if any(x.strip() for x in body): yield ' > '.join(x[1] for x in headings) or title,'\n'.join(body).strip(),page
            body=[]; headings=[x for x in headings if x[0]<level]; headings.append((level,text)); page=p
        else:
            if not body: page=p
            body.append(text)
    if any(x.strip() for x in body): yield ' > '.join(x[1] for x in headings) or title,'\n'.join(body).strip(),page
class Pipeline:
    def __init__(self,mode='structure',embed=None,collection=None):
        self.mode=mode; self.model=os.getenv('COHERE_EMBEDDING_MODEL','embed-v4.0'); self._embed=embed
        if collection is not None: self.col=collection; return
        import chromadb
        self.client=chromadb.PersistentClient(path=str(ROOT/'vector_store'))
        self.name='rag-'+mode+'-'+hashlib.sha256(("cohere:"+self.model).encode()).hexdigest()[:10]
        self.col=self.client.get_or_create_collection(self.name,metadata={'hnsw:space':'cosine'},embedding_function=None)
    def embed(self,texts,input_type="search_document"):
        if self._embed: return self._embed(texts)
        from cohere_client import call
        response=call("embed",model=self.model,texts=texts,input_type=input_type,embedding_types=["float"])
        return response.embeddings.float
    def ingest(self):
        base=ROOT/'documents'; manifest=json.loads((base/'access_manifest.json').read_text()); records=[]
        for folder in sorted(base.iterdir()):
            if not folder.is_dir(): continue
            for f in list_files(str(folder)):
                if 'error' in f: raise RuntimeError(f['error'])
                p=_safe_path(f['path']); rel=p.relative_to(base).as_posix()
                if p.suffix.lower() not in {'.pdf','.docx','.md','.txt'}: continue
                rule=manifest.get(rel,{}); roles=rule.get('allowed_roles',[])
                if not isinstance(roles,list) or any(r not in ROLES for r in roles): roles=[]
                did=rule.get('doc_id',rel); title=rule.get('title',p.stem)
                for i,(heading,text,page) in enumerate(chunks(p,title,self.mode),1):
                    meta=dict(doc_id=did,title=title,department=rule.get('department',folder.name),heading_path=heading,page=page,source=rel,sensitivity=rule.get('sensitivity','restricted'),**{f'allow_{r}':r in roles for r in ROLES})
                    records.append((f'{did}:{i}',heading+'\n'+text,meta))
        if not records: raise RuntimeError('No chunks')
        if len({r[0] for r in records})!=len(records): raise ValueError('Duplicate chunk IDs')
        # Build embeddings before replacing index; run ingestion offline, never concurrently with queries.
        vectors=[]
        for i in range(0,len(records),64): vectors.extend(self.embed([r[1] for r in records[i:i+64]]))
        old=self.col.get(include=[])['ids']
        if old: self.col.delete(ids=old)
        self.col.add(ids=[r[0] for r in records],documents=[r[1] for r in records],metadatas=[r[2] for r in records],embeddings=vectors)
        return len(records)
    def search(self,q,role,k=5,method='hybrid',rerank=False,trace=None):
        from rank_bm25 import BM25Okapi
        t=trace if trace is not None else {}; start=time.perf_counter()
        if role not in ROLES: t['filter']={'deny_all':True}; return []
        where={f'allow_{role}':True}; t['filter']=where
        a=self.col.get(where=where,include=['documents','metadatas']); ids=a['ids']; t['access_ms']=(time.perf_counter()-start)*1000
        if not ids: return []
        rows={i:dict(chunk_id=i,text=d,**m,semantic_score=None,keyword_score=None,rrf_score=0.0) for i,d,m in zip(ids,a['documents'],a['metadatas'])}
        if not all(r.get(f'allow_{role}') is True for r in rows.values()): raise PermissionError("Invalid ACL result")
        n=min(20,len(ids)); sem=[]; kw=[]; start=time.perf_counter()
        if method!='keyword':
            v=self.embed([q],input_type="search_query"); t['embedding_ms']=(time.perf_counter()-start)*1000; start=time.perf_counter()
            s=self.col.query(query_embeddings=v,where=where,n_results=n,include=['distances']); sem=s['ids'][0]
            for i,d in zip(sem,s['distances'][0]): rows[i]['semantic_score']=1-float(d)
        t['semantic_ms']=(time.perf_counter()-start)*1000; start=time.perf_counter()
        if method!='semantic':
            scores=BM25Okapi([tokens(rows[i]['text']) for i in ids]).get_scores(tokens(q))
            for i,s in zip(ids,scores): rows[i]['keyword_score']=float(s)
            kw=sorted((i for i in ids if rows[i]["keyword_score"]>0),key=lambda i:(-rows[i]['keyword_score'],i))[:n]
        t['keyword_ms']=(time.perf_counter()-start)*1000; start=time.perf_counter()
        for ranking in (sem,kw):
            for rank,i in enumerate(ranking,1): rows[i]['rrf_score']+=1/(60+rank)
        result=sorted((rows[i] for i in set(sem+kw)),key=lambda r:(-r['rrf_score'],r['chunk_id']))[:20]
        t['fusion_ms']=(time.perf_counter()-start)*1000; start=time.perf_counter()
        t['pre_rerank_candidates']=result.copy()
        # Conservative heuristic: skip only when both retrievers agree on first place.
        use_rerank=bool(result) and (rerank is True or rerank=='always' or (rerank=='adaptive' and not (sem and kw and sem[0]==kw[0]==result[0]['chunk_id'])))
        t['rerank_attempted']=use_rerank; t['rerank_used']=False; t['rerank_fallback']=False
        if use_rerank:
            from cohere_client import call, transient_error
            try:
                response=call('rerank',model=os.getenv('COHERE_RERANK_MODEL','rerank-v3.5'),query=q,documents=[r['text'] for r in result],top_n=min(k,len(result)))
            except Exception as exc:
                if not transient_error(exc): raise
                t['rerank_fallback']=True
                t['rerank_error']=type(exc).__name__
            else:
                result=[dict(result[x.index],rerank_score=x.relevance_score) for x in response.results]
                t['rerank_used']=True
        if not all(r.get(f'allow_{role}') is True for r in result): raise PermissionError("Invalid final ACL result")
        t['rerank_ms']=(time.perf_counter()-start)*1000; t['candidates']=result
        return result[:k]
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['structure','fixed'],default='structure'); a=p.parse_args(); print('Indexed chunks:',Pipeline(a.mode).ingest())
