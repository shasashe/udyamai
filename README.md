# UdyamAI

UdyamAI is a local-first business workspace for first-time and small founders in India, with a focus on women entrepreneurs. It combines an AI Co-Founder, business planning, financial calculators and government-scheme discovery in English and Hindi.

The language model and the document search run on the founder's own computer through [Ollama](https://ollama.com). No paid AI API or API key is needed.

> **Status: hackathon prototype.** UdyamAI runs on a local machine for demonstration. It is not production-ready, and it is not legal, tax or financial advice. It never confirms eligibility for a government scheme.

## Why UdyamAI

A new founder often has to work out costs, pricing, registration, GST and schemes from scattered sources, many of them written in official language. UdyamAI brings these steps together, explains them simply, and says clearly when something is not known.

Three rules guide the design:

- **Code calculates, the model explains.** Formulas run in ordinary code, not in the language model.
- **Scheme facts are quoted.** They come from government PDFs, with the file name and page number.
- **Unknown stays unknown.** Unsupported figures, names and links are filtered out of chat answers where they are detected.

## Implemented features

| Area | What works now | Limitations |
|---|---|---|
| **AI Co-Founder** | Chat in English and Hindi with saved conversations for signed-in users and business context. Guests get 20 answers. | Answers can take from about 20 seconds to over a minute, depending on the computer. Gemma 3 4B is a small model and can make mistakes. |
| **Plan** | Idea test, numbers, business plan, funding readiness and pitch, with saved history. | Drafts to review and edit, not market research. |
| **Money** | Calculators for startup budget, product costing, selling price, profit and loss, unit economics, break-even, cash flow and scenarios, with a dashboard of saved calculations. | Results depend on the figures entered. The dashboard shows saved calculations, not actual accounts. |
| **Market prices** | Search of wholesale mandi records from an included AGMARKNET file. | One date only (11 December 2026). Not live and not retail prices. |
| **Sell** | Products, stock, orders and a shareable shop catalogue. | Stored in the browser. No online payments or public storefront. |
| **Government schemes** | Search across six central-government PDFs, with quotations and page numbers. | Central schemes only. The PDFs may be out of date. See [Responsible AI](#security-privacy-and-responsible-ai). |
| **Support** | Compliance checklist, GST guidance, Udyam registration steps and a glossary. | Educational guidance. Confirm on the official portals. |
| **Accounts** | Sign-up, sign-in, password change and guest mode. | No email verification or forgotten-password recovery. |

## Technology

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS and JavaScript, with no framework or build step |
| Backend | Python and FastAPI |
| Language model | Gemma 3 4B (`gemma3:4b`) through Ollama |
| Embeddings | BGE-M3 (`bge-m3`) through Ollama |
| Vector search | ChromaDB |
| Storage | SQLite, and browser storage for guests and the Sell section |
| PDF reading | PyMuPDF, with Tesseract for scanned pages |
| Password hashing | Argon2id |

## Architecture

```mermaid
flowchart LR
    U[Founder's browser] -->|port 5500| F[Frontend]
    F -->|JSON, port 8000| B[FastAPI backend]
    B --> C[Financial calculators]
    B --> S[(SQLite: accounts, chats, plans)]
    B --> M[(SQLite: mandi prices)]
    B --> R[Scheme search]
    R --> V[(ChromaDB)]
    R --> E[BGE-M3 on Ollama]
    B --> G[Gemma 3 4B on Ollama]
    G --> K[Answer checks]
    K --> F
```

For a chat question, the backend:

1. detects what the question is about;
2. collects relevant facts, such as founder details, calculation results, scheme passages or mandi records;
3. sends them to Gemma with the question;
4. checks the answer for unsupported claims, and adds quoted scheme facts when a scheme matches.

### Scheme document retrieval

1. The six PDFs in `data/Schemes/Central/raw/` are read page by page and split into 288 passages.
2. BGE-M3 turns each passage into a 1,024-number vector, stored in ChromaDB.
3. A search combines meaning (65%) with exact keywords (35%), and drops weak matches.
4. Results show quotations with the PDF name and page, and list what must still be confirmed officially.

### Project structure

```text
backend/
  main.py                  API routes and chat flow
  services/                Calculators, scheme search, accounts, history, answer checks
frontend/                  Web interface
data/
  price_list.csv           AGMARKNET wholesale price records
  Schemes/Central/raw/     Six central-government PDFs
tests/                     Python and JavaScript tests
import_agmarknet.py        Builds the mandi price database
```

More detail on the backend is in [backend/README.md](backend/README.md).

## Run it on macOS

### Requirements

- macOS with [Homebrew](https://brew.sh)
- Python 3.12. A fresh install currently fails on Python 3.15, because a ChromaDB dependency has no build for it.
- About 5 GB of free disk space for the two models
- Node.js, only for the JavaScript tests

### 1. Install the tools and models

```sh
brew install python@3.12 tesseract
brew install --cask ollama
```

Open the Ollama app, then run:

```sh
ollama pull gemma3:4b
ollama pull bge-m3
```

### 2. Install UdyamAI

```sh
git clone <repository-url>
cd <repository-folder>
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

### 3. Build the local data

Run this once. It takes a few minutes and needs Ollama running.

```sh
python import_agmarknet.py
python -m backend.services.scheme_ingestion
```

Warnings from MuPDF about one PDF are expected. The scheme index should report 6 documents and 0 failed.

### 4. Start the app

Start the backend:

```sh
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the same folder, start the frontend:

```sh
python3 -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

Open <http://127.0.0.1:5500>. To check that the backend can reach Ollama and Gemma, open <http://127.0.0.1:8000/api/health>.

## Tests

With the virtual environment active and the local data built:

```sh
python -m unittest discover -s tests
node --test tests/*.test.js
```

Results on 1 January 2027: all 295 Python tests passed. 132 of 134 JavaScript tests passed. Two dashboard tests in `tests/financial_dashboard.test.js` fail and are a known issue.

Most tests use a simulated language model. Two scheme-search tests use real BGE-M3 and ChromaDB, and are skipped if Ollama is not running. Passing tests do not guarantee the quality of every AI answer.

## Security, privacy and responsible AI

**Data.** Accounts, conversations and plans are stored in a local SQLite file that Git ignores. This file is not encrypted, so anyone with access to the computer's files could read it. Passwords are stored as Argon2id hashes.

**Network use.** Chat prompts and documents are processed by Ollama on the same computer. Two features can contact other services:

- Fonts load from Google Fonts.
- Voice input uses the browser's speech recognition, which may send audio to the browser's provider.

**Access.** Session cookies are HttpOnly, and repeated failed sign-ins are limited. The app is meant for `127.0.0.1` only and has not had an independent security audit. Do not put it on the public internet as it is.

**Schemes.** UdyamAI shows what the indexed documents say. It does not decide eligibility, confirm that applications are open, or submit applications. Some indexed documents describe past periods: the PMFME guidelines, for example, cover 2020-21 to 2024-25. Always check with the official portal, office or bank.

**AI answers.** Automatic checks reduce invented figures, names and links, but cannot remove every mistake.

### Known issues

- Chat can leave the prices out of a mandi answer, because the figure check removes them. The Market prices page shows them.
- If a founder types their costs into the chat, the same check can remove a correct result. The Money calculators are the reliable way to get one.

## Future possibilities

None of these are built yet:

- State-government schemes, and a regular process for updating documents
- Live market prices from an official source
- More Indian languages
- Password recovery and email verification
- Encrypted storage and a security review before any public deployment
- Testing with founders, and a measured evaluation of answer quality

## Sources

The scheme PDFs are publications of Government of India bodies, and the price records come from AGMARKNET. They are included for demonstration, and rights remain with their publishers. UdyamAI is an independent project and is not affiliated with or endorsed by any government body.
