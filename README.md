# Voice Khata — Desktop-First Website & Bahi-Khata Accounting

A complete desktop-first web application for Indian village shopkeepers and small retail businesses, pairing **traditional Bahi-Khata accounting clarity** with **Sarvam AI (`saaras:v4`)** voice transcription and **Google Gemini (`gemini-3.5-flash-lite`)** structured extraction over a deterministic **SQLite + Python integer-paise** ledger.

## Tech Stack

- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS v4, shadcn/ui-style Radix primitives, Lucide icons
- **Backend**: Python 3.11+, FastAPI, Uvicorn, SQLite (`database.py`, `ledger.py`, `ai_service.py`)
- **AI Engines**:
  - Speech-to-Text: **Sarvam AI `saaras:v4`** (`sarvamai` SDK) — Hindi, Bengali, English, automatic language detection, code-mixed speech
  - Transaction Extraction: **Google Gemini `gemini-3.5-flash-lite`** (`google-genai` SDK)

## Running the Desktop Website

1. Install Python dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Configure `.env` (copied from `.env.example`) with `GEMINI_API_KEY` and `SARVAM_API_KEY`.

3. Build the React frontend:

   ```bash
   cd frontend
   npm install
   npm run build
   cd ..
   ```

4. Start the unified FastAPI + React web server:

   ```bash
   uvicorn api:app --host 127.0.0.1 --port 8000
   ```

   Open **http://127.0.0.1:8000** in your desktop browser (1366px / 1440px optimized, responsive on tablet and mobile).

*(For frontend hot-reload during development, run `uvicorn api:app --port 8000` and `cd frontend && npm run dev` at `http://localhost:5173`. The legacy Streamlit prototype remains runnable via `streamlit run app.py`.)*

## Running Automated Tests

```bash
pytest -v
```
