"""Create 8 dummy resumes under resumes/ (.txt, .pdf, .docx). Run once after install."""

from pathlib import Path

from docx import Document
from fpdf import FPDF

ROOT = Path(__file__).resolve().parent
RESUME_DIR = ROOT / "resumes"


def write_txt(name: str, body: str) -> None:
    (RESUME_DIR / name).write_text(body.strip() + "\n", encoding="utf-8")


def write_pdf(name: str, body: str) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.set_left_margin(15)
    pdf.set_right_margin(15)
    pdf.set_xy(15, 15)
    for line in body.strip().splitlines():
        pdf.set_x(15)
        pdf.multi_cell(pdf.epw, 6, line if line.strip() else " ")
    pdf.output(str(RESUME_DIR / name))


def write_docx(name: str, body: str) -> None:
    doc = Document()
    for line in body.strip().splitlines():
        doc.add_paragraph(line)
    doc.save(str(RESUME_DIR / name))


RESUMES = [
    (
        "pdf",
        "resume_john_doe.pdf",
        """
JOHN DOE
Software Engineer  |  john.doe@email.com  |  Bengaluru

SUMMARY
Backend engineer with 5 years of Python experience building APIs and data pipelines.

SKILLS
Python, FastAPI, Django, PostgreSQL, Redis, Docker, AWS

EXPERIENCE
Senior Software Engineer, Nimbus Labs (2022-present)
- Designed REST APIs in Python/FastAPI serving 2M requests/day
- Reduced job latency 40% by rewriting ETL workers

Software Engineer, Coral Systems (2019-2022)
- Maintained Django monolith and PostgreSQL schemas

EDUCATION
B.Tech Computer Science, NIT Trichy
""",
    ),
    (
        "txt",
        "resume_jane_smith.txt",
        """
JANE SMITH
Java Backend Developer  |  jane.smith@email.com  |  Pune

SUMMARY
JVM engineer focused on high-throughput payment services. No Python production work.

SKILLS
Java, Spring Boot, Kafka, MySQL, Kubernetes

EXPERIENCE
Backend Engineer, PayOrbit (2021-present)
- Built settlement services in Spring Boot
- Owned Kafka consumer groups for transaction events

EDUCATION
B.E. Information Technology, COEP
""",
    ),
    (
        "docx",
        "resume_alex_kumar.docx",
        """
ALEX KUMAR
Machine Learning Engineer  |  alex.kumar@email.com  |  Hyderabad

SUMMARY
ML engineer using Python for model training, evaluation, and deployment.

SKILLS
Python, PyTorch, scikit-learn, pandas, MLflow, AWS SageMaker

EXPERIENCE
ML Engineer, VisionGrid (2020-present)
- Trained image classifiers in Python/PyTorch
- Shipped batch inference jobs on SageMaker

EDUCATION
M.Tech AI, IIIT Hyderabad
""",
    ),
    (
        "pdf",
        "resume_priya_sharma.pdf",
        """
PRIYA SHARMA
Data Scientist  |  priya.sharma@email.com  |  Mumbai

SUMMARY
Data scientist with Python experience in analytics, feature stores, and dashboards.

SKILLS
Python, SQL, pandas, scikit-learn, Tableau, dbt

EXPERIENCE
Data Scientist, InsightForge (2021-present)
- Built churn models in Python
- Partnered with product on experiment design

EDUCATION
M.Sc. Statistics, University of Mumbai
""",
    ),
    (
        "txt",
        "resume_michael_chen.txt",
        """
MICHAEL CHEN
Frontend Engineer  |  michael.chen@email.com  |  Remote

SUMMARY
UI engineer specializing in React and design systems. Mentions JavaScript, not Python.

SKILLS
JavaScript, TypeScript, React, Next.js, CSS, Playwright

EXPERIENCE
Frontend Engineer, Pixelhouse (2020-present)
- Led design-system adoption across 4 product squads
- Improved Lighthouse performance scores from 62 to 94

EDUCATION
B.S. Computer Science, University of Washington
""",
    ),
    (
        "docx",
        "resume_sara_ahmed.docx",
        """
SARA AHMED
DevOps Engineer  |  sara.ahmed@email.com  |  Delhi

SUMMARY
Platform engineer for CI/CD and cloud infrastructure. Occasional Python scripting.

SKILLS
Terraform, Kubernetes, GitHub Actions, AWS, Python, Bash

EXPERIENCE
DevOps Engineer, CloudNest (2019-present)
- Automated environment provisioning with Terraform
- Wrote Python scripts to audit IAM policies

EDUCATION
B.Tech ECE, Delhi Technological University
""",
    ),
    (
        "txt",
        "resume_rohan_patel.txt",
        """
ROHAN PATEL
Python Backend Developer  |  rohan.patel@email.com  |  Ahmedabad

SUMMARY
Early-career engineer with strong Python experience and internship at a SaaS startup.

SKILLS
Python, Flask, SQLAlchemy, pytest, Docker

EXPERIENCE
Software Engineer Intern, Stackly (2023-2024)
- Implemented billing webhooks in Flask
- Increased pytest coverage from 41% to 78%

EDUCATION
B.Tech Computer Engineering, Nirma University
""",
    ),
    (
        "txt",
        "resume_emily_watson.txt",
        """
EMILY WATSON
Product Manager  |  emily.watson@email.com  |  London

SUMMARY
B2B product manager. Comfortable with SQL dashboards; does not write Python.

SKILLS
Product strategy, user research, SQL, Amplitude, Jira

EXPERIENCE
Product Manager, Northbeam (2018-present)
- Launched onboarding that cut time-to-value by 30%
- Ran discovery interviews with 80 enterprise customers

EDUCATION
MBA, London Business School
""",
    ),
]


def main() -> None:
    RESUME_DIR.mkdir(exist_ok=True)
    for kind, name, body in RESUMES:
        if kind == "txt":
            write_txt(name, body)
        elif kind == "pdf":
            write_pdf(name, body)
        elif kind == "docx":
            write_docx(name, body)
        print("wrote", name)
    print("Done:", len(RESUMES), "resumes in", RESUME_DIR)


if __name__ == "__main__":
    main()
