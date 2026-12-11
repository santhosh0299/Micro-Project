# MathReview AI

**AI explains, Python verifies, and students learn.**

A Streamlit-based mathematics learning platform with:
- Student and teacher dashboards
- Student registration and login
- Natural-language and arithmetic-expression solving
- Step-by-step calculation review
- Error detection and error replay
- Question library and adaptive practice
- Optional OpenAI-powered explanation and image OCR
- Downloadable solution image and PDF
- SQLite attempt history and analytics

## 1. Install

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## 2. Configure optional AI

Copy `.env.example` to `.env` and add your OpenAI API key.
The basic arithmetic solver works without an API key. AI-based interpretation and image OCR require a key.

## 3. Run

```powershell
python -m streamlit run app.py
```

## Demo teacher account

- Email: `teacher@mathreview.ai`
- Password: `Teacher@123`

Students register through the application. Public registration only creates student accounts; teacher accounts are not self-assignable.

## Important notes

- The built-in deterministic solver supports common arithmetic, percentage, profit/loss, simple-interest, ratio, and linear-equation patterns.
- For unsupported word problems, it asks for clarification or uses optional AI assistance. AI explanations are labelled and must not be treated as independently verified proofs.
- Arithmetic expressions are evaluated using a restricted AST evaluator.
- Uploaded image OCR requires an OpenAI API key. Extracted text is shown for confirmation before solving.
- This is a student project prototype. Change the demo teacher password before any shared deployment, use HTTPS, add rate limiting, and review access controls before production use.
