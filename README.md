# Travel Reimbursement Approval Agent

HCLTech GenAI Developer case study — Aditya Choudhary.

**Run this: `adityachoudhary.ipynb`** — that notebook is the assessed deliverable
and runs top-to-bottom on its own; everything below is just how the repo
around it is organized.

```
hcl_tech/
├── adityachoudhary.ipynb   ← open and run this (Kernel → Restart & Run All)
├── src/                    ← supporting modules the notebook imports
│   ├── policy.py           ← Appendix A, structured
│   ├── claims.py           ← Appendix B, the 5 sample claims
│   ├── tools.py            ← 7 tools + Groq function-calling schemas
│   ├── schemas.py          ← Pydantic output contract
│   ├── guardrails.py       ← deterministic post-LLM rule enforcement
│   ├── agent.py             ← the agent loop (Groq + tools + retries + fallbacks)
│   └── dashboard.py          ← results table + charts
├── outputs/                  ← results.json + dashboard.png land here after running
├── screenshots/               ← UI SS_1.png goes here
├── requirements.txt
└── .env.example
```

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env        # then add your GROQ_API_KEY
jupyter notebook adityachoudhary.ipynb
```

Full setup notes, environment variables, design rationale, and assumptions
are all in the notebook itself (the assignment asks for these to live there).
