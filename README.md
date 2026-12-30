# 🎓 AI Technical Classroom Tutor

Turn any topic or uploaded document into narrated, animated lesson videos, then study it with Q&A, quizzes, notes, flashcards and flowcharts. Built with Streamlit and Groq.

## Features

**Classroom Tutor (main page)**
- Topic or document → chapter breakdown → one video per chapter (or batch)
- Narration in many languages; on-screen text stays English
- Per-video quiz, summary, notes, flashcards and flowchart
- Video library in the sidebar with YouTube-style keyboard shortcuts

**Document Studio (`pages/2_Document_Studio.py`)**
- Upload PDF, DOCX, TXT, MD or images (scanned files are read with OCR)
- 💬 **Ask**: chat with your document, with source excerpts shown
- 📄 Summary · 🗒️ Notes (downloadable `.md`) · 🃏 Flashcards · 🔀 Flowchart · 📝 Quiz
- Long documents are condensed section by section, so everything covers the whole file

## How Q&A works

| Document size | Behaviour |
|---|---|
| ≤ 12,000 chars | Sent to the model whole |
| Larger | Chunked (1500 chars, 200 overlap), ranked by keyword (TF-IDF) + semantic similarity, merged with reciprocal rank fusion, top 5 sent |

Without `sentence-transformers`, it falls back to keyword-only search.

## Project structure

```
├── Classroom_Tutor.py          # main app (Streamlit entry point)
├── google_auth.py              # Gmail / Google OAuth 2.0 sign-in
├── gdrive_store.py             # per-user Google Drive video storage
├── document_tools.py           # text extraction (PDF/DOCX/TXT/OCR)
├── composer.py                 # builds the final lesson video
├── voice.py                    # narration voices / TTS (Edge TTS)
├── test.py
├── requirements.txt
├── .env / .env.example         # GROQ_API_KEY + Google OAuth credentials
├── agents/
│   ├── lesson_agent.py         # lessons, subtopics, quiz
│   ├── youtube_agent.py        # study pack (summary, notes, cards, flowchart)
│   └── document_agent.py       # RAG Q&A + long-document condensing
├── pages/
│   ├── 1_YouTube_Study_Pack.py
│   └── 2_Document_Studio.py
└── video/                      # scene renderers
    ├── renderer.py             # scene dispatcher
    ├── theme.py
    ├── title.py · handwriting.py · equation.py · diagram.py · graph.py
    ├── code.py · example.py · animation.py · classroom.py
    └── summary.py
```

## Setup

```bash
pip install -r requirements.txt
```

- `sentence-transformers` is optional (semantic search, pulls in PyTorch). Remove it from `requirements.txt` for keyword-only Q&A.
- Install the **Tesseract** binary for OCR on images and scanned PDFs (or set `TESSERACT_CMD` to its path).
- Get a free Groq key at [console.groq.com/keys](https://console.groq.com/keys), then paste it in the sidebar and click **Connect**, or set `GROQ_API_KEY` in `.env`.

### Google Login & Google Drive setup

Every user signs in with their own Gmail account, and every generated video (plus its `lesson.json` for quizzes/study materials) is saved inside that user's own Google Drive folder: **`AI Technical Tutor Videos`**.

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. Go to **APIs & Services → Library** and enable **Google Drive API**.
3. Go to **APIs & Services → OAuth consent screen**:
   - Choose **External** (so any Gmail user can sign in).
   - Add app name and contact email.
   - Under **Scopes**, add `openid`, `userinfo.email`, `userinfo.profile`, and `.../auth/drive.file`.
   - While in **Testing** mode, add the Gmail addresses you want to allow under **Test users** (publish the app when you want *anyone* with a Gmail account to log in).
4. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**.
   - **Authorized redirect URIs**: add `http://localhost:8501` (and your deployed URL if hosting online, e.g. `https://your-app.streamlit.app`).
5. Copy the **Client ID** and **Client secret** into `.env` (or `.streamlit/secrets.toml` on Streamlit Cloud):
   ```env
   GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your-client-secret
   GOOGLE_REDIRECT_URI=http://localhost:8501
   ```
   *(Alternatively, download the JSON file and save it as `client_secret.json` in the project root — it is already git-ignored.)*

## Run

```bash
streamlit run Classroom_Tutor.py
```

Use the sidebar page menu to switch to **Document Studio**.

## Notes

- The API key is kept in memory only and never written to disk.
- The first semantic-search run downloads the `all-MiniLM-L6-v2` model (~90 MB).
- If the console fills with `torchvision` tracebacks, they're harmless watcher noise from `transformers`. Silence them with `.streamlit/config.toml`:
  ```toml
  [server]
  fileWatcherType = "none"
  ```
- Condensing very long documents makes up to 20 Groq calls and may hit free-tier rate limits.