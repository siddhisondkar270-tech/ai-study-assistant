## StudySpark-AI Study Notes & Quiz Generator 

A full-stack **Python**, **Flask**, and **SQLite** study assistant that turns lecture notes into concise revision summaries, interactive multiple-choice quizzes, and saved flashcards.

## Features
- **Instant Study Sets:** Converts any syllabus topic or lecture paragraph into key bullet takeaways, practice MCQs, and revision flashcards.
- **Dual-Mode Engine:** Supports **Google Gemini ('GEMINI_API_KEY')** for generative AI output with an automatic offline fallback extractor when no API key is configured.
- **Presistent SQLite Flashcard Deck:** Save and delete key revision flashcards across sessions.

## Architecture
- **Frontend ('templates/index.html'):** Clean two-column study dashboard rendered dynamically via Jinja2.
- **Backend ('app.py'):** Flask routes handling note extraction, interactive quiz generation, and SQLite CRUD operations.
- **Deployment:** Hosted on **Microsoft Azure App Service (Linux)** with automated **GitHub Actions** CI/CD.

## Quick Start 
'''bash
pip install -r requirements.txt
python app.py
'''
Open 'http://127.0.0.1:5000' in your browser.

## Author
**Siddhi Sondkar** – BCA (Hons) Student ('siddhisondkar.me')
