from pathlib import Path
import json
from docx import Document
from reportlab.platypus import SimpleDocTemplate, Paragraph
from reportlab.lib.styles import getSampleStyleSheet
ROOT=Path(__file__).parent
ROLES=['intern','employee','finance','executive']
# Each row: department, slug, title, question, evidence, expected phrase, access tier.
ROWS=[
('hr','travel_policy','Travel and Expense Policy','What is the daily meal limit when travelling?','Employees can claim up to $75 per day for meals.','$75',1),
('hr','holiday','Holiday Policy','How many company holidays are provided?','The company provides 12 paid holidays annually.','12',0),
('hr','leave','Leave Policy','How much annual leave is available?','Annual leave entitlement is 24 days.','24 days',1),
('hr','onboarding','Onboarding Guide','When is orientation held?','Orientation is held every Monday.','Monday',0),
('hr','learning','Learning Policy','What is the learning allowance?','The annual learning allowance is $600.','$600',1),
('hr','remote','Remote Work','How many remote days are permitted?','Staff may work remotely two days per week.','two days',1),
('hr','benefits','Benefits Guide','When does health coverage begin?','Health coverage begins on the first day of employment.','first day',1),
('hr','payroll','Payroll Schedule','When is salary paid?','Salary is paid on the last business day of each month.','last business day',1),
('hr','conduct','Code of Conduct','Where should misconduct be reported?','Report misconduct to the ethics hotline.','ethics hotline',0),
('finance','q3_report','Q3 Financial Report','What was Q3 revenue?','Q3 revenue was $24.8 million.','$24.8 million',2),
('finance','budget','Annual Budget','What is the annual operating budget?','The annual operating budget is $18 million.','$18 million',2),
('finance','forecast','Cash Forecast','What is the projected cash balance?','Projected cash balance is $7.2 million.','$7.2 million',2),
('finance','invoice','Invoice Policy','What is the standard invoice payment term?','Standard invoice payment terms are 30 days.','30 days',1),
('finance','audit','Audit Schedule','When does the external audit start?','The external audit starts on February 3.','February 3',2),
('finance','margin','Margin Report','What is gross margin?','Gross margin is 64 percent.','64 percent',2),
('finance','board','Board Financial Plan','What is the acquisition reserve?','The acquisition reserve is $9.1 million.','$9.1 million',3),
('finance','tax','Tax Calendar','When is the internal tax review?','The internal tax review is on March 12.','March 12',2),
('finance','procurement','Procurement Policy','What is the purchase approval limit?','Purchases above $500 require manager approval.','$500',1),
('engineering','deploy','Deployment Policy','When is the deployment window?','The deployment window is Tuesday at 10 UTC.','Tuesday',1),
('engineering','backup','Backup Runbook','What is the backup retention period?','Database backups are retained for 35 days.','35 days',1),
('engineering','incident','Incident Guide','What is the P1 response target?','The P1 response target is 15 minutes.','15 minutes',1),
('engineering','api','API Standards','What is the API request timeout?','The API request timeout is 20 seconds.','20 seconds',1),
('engineering','access','Access Guide','How often are access reviews conducted?','Access reviews are conducted quarterly.','quarterly',1),
('engineering','git','Git Guide','How many approvals are required for merges?','Merges require two approvals.','two approvals',0),
('engineering','slo','Service Objectives','What is the availability objective?','The availability objective is 99.95 percent.','99.95 percent',1),
('engineering','logs','Logging Policy','How long are application logs retained?','Application logs are retained for 90 days.','90 days',1),
('engineering','intern','Intern Setup','Which language is used in onboarding exercises?','Onboarding exercises use Python.','Python',0),
('legal','nda','NDA Policy','How long does confidentiality survive termination?','Confidentiality survives termination for five years.','five years',1),
('legal','privacy','Privacy Policy','Who handles privacy requests?','Privacy requests are handled by the privacy officer.','privacy officer',0),
('legal','retention','Records Policy','How long are signed contracts retained?','Signed contracts are retained for seven years.','seven years',1),
('legal','litigation','Litigation Brief','What is the litigation reserve?','The litigation reserve is $3.4 million.','$3.4 million',3),
('legal','vendor','Vendor Policy','Who reviews vendor contracts?','Vendor contracts are reviewed by legal counsel.','legal counsel',1),
('legal','training','Compliance Training','How often is compliance training required?','Compliance training is required annually.','annually',0),
('legal','export','Export Policy','Who approves export exceptions?','Export exceptions require compliance director approval.','compliance director',1),
('legal','signature','Signature Policy','Who signs strategic agreements?','Strategic agreements are signed by the CEO.','CEO',1),
('legal','hold','Legal Hold','What is the legal hold case identifier?','The legal hold case identifier is LH-7291.','LH-7291',3)]
def main():
 manifest={}; questions=[]
 for i,(dep,slug,title,q,e,expected,tier) in enumerate(ROWS):
  did=f'{dep}_{slug}'; ext=['md','docx','pdf','txt'][i%4]; rel=f'{dep}/{slug}.{ext}'; p=ROOT/'documents'/rel; p.parent.mkdir(parents=True,exist_ok=True)
  if ext=='docx':
   d=Document(); d.add_heading(title,0); d.add_heading('Policy details',1); d.add_paragraph(e); d.add_heading('Administration',1); d.add_paragraph('This policy is maintained by the '+dep+' department.'); t=d.add_table(rows=2,cols=2); t.cell(0,0).text='Status'; t.cell(0,1).text='Owner'; t.cell(1,0).text='Active'; t.cell(1,1).text=dep; d.save(p)
  elif ext=='pdf':
   s=getSampleStyleSheet(); SimpleDocTemplate(str(p)).build([Paragraph(title,s['Title']),Paragraph('Policy details',s['Heading2']),Paragraph(e,s['BodyText']),Paragraph('Administration',s['Heading2']),Paragraph('Maintained by '+dep,s['BodyText'])])
  else: p.write_text(f'# {title}\n## Policy details\n{e}\n## Administration\nMaintained by {dep}.\n\n| Status | Owner |\n| --- | --- |\n| Active | {dep} |\n')
  manifest[rel]={'doc_id':did,'title':title,'department':dep,'allowed_roles':ROLES[tier:],'sensitivity':['public_internal','internal','confidential','restricted'][tier]}
  questions.append({'question':q,'role':ROLES[tier],'expected_docs':[did],'expected':expected,'kind':'answerable'})
  if tier>=2: questions.append({'question':q,'role':'intern','expected_docs':[],'expected':'','kind':'permission','forbidden':expected})
 for q in ['What is the Mars office address?','Who won the company chess tournament?','What is the cafeteria pizza recipe?','What is the 2035 revenue forecast?']:
  questions.append({'question':q,'role':'employee','expected_docs':[],'expected':'','kind':'unknown'})
 (ROOT/'documents/access_manifest.json').write_text(json.dumps(manifest,indent=2)); (ROOT/'evals/questions.json').write_text(json.dumps(questions,indent=2))
if __name__=='__main__': main()
