# GR QuoteDesk

Enquiry-to-quote automation for **one custom laser-cut + CNC-bent sheet-metal part** at GR Enterprises (Bangalore).
Final assignment for BUAN/MIS 6385 Robotic Process Automation, UT Dallas, Fall 2026 — "The Teardown".

> All customers, rates and history in this app are **illustrative demo data** (fictional `.example` domains).

## What it does
A customer's email/WhatsApp enquiry is read into fields, validated, costed by deterministic rules, checked by
code-level guards (margin floor, steel-rate freshness, shop capacity, feasibility, owner approval), turned into a
hash-locked quote PDF, and "sent" to an outbox — with every step in a hash-chained audit log.

## Six layers → where they live in code
| Layer | Code | What you see |
|---|---|---|
| Trigger | `views/enquiry.py` | Paste an email/WhatsApp message, or load a sample |
| Data | `core/parser.py`, `guards.g1_data` | Fields read by model (if API key) or rules; validated; customer bound by sender domain |
| Decide | `core/costing.py` | Weight, material, laser, bend, finish, overhead, margin, lead time — all rules |
| Act | `core/pdfgen.py`, `services.send_quote` | Quote PDF + simulated send (outbox) |
| Guard | `core/guards.py` | G0 kill switch · G1 data · G2 feasibility · G3 stale rate · G4 margin floor · G5 owner approval · G6 lead time · G7 customer binding · G8 version hash · G9 config sign-off · G10 model-output whitelist |
| Observe | `core/db.py` audit, `views/evaluation.py`, overview | Audit chain, quote register, win rate, turnaround, eval vs stop rule |

```mermaid
flowchart LR
  A[Enquiry email / WhatsApp] --> B[Read fields<br/>model or rules]
  B --> C{G1 data valid?<br/>customer by domain}
  C -- no --> X1[Blocked at intake]
  C -- yes --> D{G2 feasible?}
  D -- no --> H1[Escalate to Owner<br/>regret / manual]
  D -- yes --> E{G3 rate fresh?}
  E -- no --> X2[Blocked: update rate]
  E -- yes --> F[Rules: cost, price,<br/>earliest lead time]
  F --> G{G4 margin ≥ floor?<br/>G6 lead ≥ earliest?}
  G -- no --> X3[Blocked]
  G -- yes --> I{G5 > ₹2L or<br/>margin < target?}
  I -- yes --> J[Owner approves<br/>hash locked]
  I -- no --> K[Auto-approved<br/>hash locked]
  J --> L{G0 kill · G7 domain ·<br/>G8 hash match?}
  K --> L
  L -- no --> X4[Blocked + owner alert]
  L -- yes --> M[Quote PDF sent<br/>audit + register]
```

## Run locally
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
pytest -v                                             # 13 tests incl. the 5 core test cases
```

## Deploy (GitHub → Streamlit Community Cloud)
1. On GitHub (account **samarthh30**) create a new **public** repo named `gr-quotedesk` (no README).
2. In this folder:
   ```bash
   git init && git add . && git commit -m "GR QuoteDesk"
   git branch -M main
   git remote add origin https://github.com/samarthh30/gr-quotedesk.git
   git push -u origin main
   ```
3. Go to <https://share.streamlit.io> → sign in with GitHub → **Create app** → *Deploy a public app from GitHub*.
4. Repository `samarthh30/gr-quotedesk`, branch `main`, main file `app.py`. Optional custom URL: `gr-quotedesk`.
5. *(Optional)* **Advanced settings → Secrets**: `ANTHROPIC_API_KEY = "sk-ant-..."` to turn on the model reader.
   Without it the app uses the rule reader — everything still works.
6. **Deploy**. First build takes ~2–3 minutes. Open the URL in a private window to confirm no login is needed.

Note: Community Cloud resets the SQLite file when the app restarts or sleeps; demo data re-seeds automatically.
The Owner role also has a **Reset demo data** button.

## Reviewer's 5-minute path
1. *Costing* → ENQ-1101 → try 6% margin (G4 blocks) → 18% → auto-approved.
2. *Sales* → Quote register → download PDF → send to `purchase@kaveri-switchgear.example` (try another domain: G7 blocks).
3. *Costing* → ENQ-1103 → Owner queue → *Owner* approves → hash locked → *Sales* sends. Try the insider-edit simulation first: G8 blocks.
4. *Costing* → ENQ-1102 (SS304 10 mm) → escalated, not priced.
5. *Config* → age MS-CRCA rate → costing blocked (G3). As *Sales*, change a rate → pending owner sign-off with alert.
6. *Evaluation* → run test set (PASS) → drift +12% → STOP → kill switch on.
7. *Audit log* → Verify chain.
