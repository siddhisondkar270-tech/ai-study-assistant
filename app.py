import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from flask import Flask, jsonify, render_template, request

try:
    from google import genai
    from google.genai.errors import APIError as GeminiAPIError
except ImportError:
    genai = None

    class GeminiAPIError(Exception):
        pass


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "study_notes.db"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024


@contextmanager
def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database():
    with get_db_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS flashcards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                front TEXT NOT NULL,
                back TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def extract_sentences(notes):
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", notes)
        if sentence.strip()
    ]
    return sentences


def create_local_study_set(subject, notes):
    sentences = extract_sentences(notes)
    if not sentences:
        sentences = [notes.strip()]

    stop_words = {
        "about", "after", "also", "among", "because", "been", "being", "between",
        "could", "does", "during", "each", "from", "have", "into", "more", "most",
        "other", "over", "such", "than", "that", "their", "there", "these", "they",
        "this", "those", "through", "under", "using", "very", "which", "while",
        "with", "would", "your",
    }
    words = [
        word for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", notes)
        if word.lower() not in stop_words
    ]
    frequencies = Counter(word.lower() for word in words)
    display_words = {}
    for word in words:
        display_words.setdefault(word.lower(), word)
    ranked_terms = [
        display_words[word]
        for word, _ in frequencies.most_common()
    ]

    summary = sentences[:5]
    quiz = []
    flashcards = []
    used_terms = set()

    for sentence in sentences:
        if len(quiz) >= 4 or len(flashcards) >= 4:
            break
        sentence_terms = [
            word for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence)
            if word.lower() not in stop_words
        ]
        term = next(
            (word for word in sentence_terms if word.lower() not in used_terms),
            None,
        )
        if not term:
            continue
        used_terms.add(term.lower())

        question_stem = re.sub(
            rf"\b{re.escape(term)}\b",
            "_____",
            sentence,
            count=1,
            flags=re.IGNORECASE,
        )
        choices = [term]
        for distractor in ranked_terms:
            if distractor.lower() not in {choice.lower() for choice in choices}:
                choices.append(distractor)
            if len(choices) == 4:
                break
        for fallback_choice in (
            "Not mentioned in the notes",
            "A different concept",
            "None of these",
        ):
            if len(choices) == 4:
                break
            if fallback_choice.lower() not in {choice.lower() for choice in choices}:
                choices.append(fallback_choice)

        quiz.append(
            {
                "question": f"Complete the statement: {question_stem}",
                "options": choices,
                "correct_index": 0,
                "explanation": sentence,
            }
        )
        flashcards.append(
            {
                "front": f"What do your notes say about {term}?",
                "back": sentence,
            }
        )

    if not quiz:
        quiz.append(
            {
                "question": "Which subject are these notes about?",
                "options": [subject, "A different subject", "Not specified", "None of these"],
                "correct_index": 0,
                "explanation": f"You entered these notes under {subject}.",
            }
        )
        flashcards.append(
            {
                "front": f"What subject are these notes about?",
                "back": subject,
            }
        )

    return {"summary": summary, "quiz": quiz, "flashcards": flashcards}


def generate_with_gemini(subject, notes):
    if genai is None:
        raise RuntimeError(
            "The Gemini package is not installed. Install dependencies from requirements.txt."
        )
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = f"""
Create a study set from the lecture notes below. Return only valid JSON with this shape:
{{
  "summary": ["short bullet point"],
  "quiz": [
    {{
      "question": "question text",
      "options": ["option 1", "option 2", "option 3", "option 4"],
      "correct_index": 0,
      "explanation": "why the answer is correct"
    }}
  ],
  "flashcards": [{{"front": "question", "back": "answer"}}]
}}
Provide 3-5 concise summary bullets, 3-5 multiple-choice questions, and 3-5 useful flashcards.
Every correct_index must be the zero-based index of the correct option.
Subject: {subject}
Lecture notes:
{notes}
"""
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    response_text = (response.text or "").strip()
    fenced_json = re.search(r"```(?:json)?\s*(.*?)```", response_text, re.DOTALL)
    if fenced_json:
        response_text = fenced_json.group(1).strip()
    data = json.loads(response_text)
    return validate_study_set(data)


def validate_study_set(data):
    if not isinstance(data, dict):
        raise ValueError("The study set response was not a JSON object.")

    summary = data.get("summary")
    quiz = data.get("quiz")
    flashcards = data.get("flashcards")
    if not isinstance(summary, list) or not all(isinstance(item, str) for item in summary):
        raise ValueError("The generated summary was incomplete.")
    if not isinstance(quiz, list) or not quiz:
        raise ValueError("No quiz questions were generated.")
    if not isinstance(flashcards, list) or not flashcards:
        raise ValueError("No flashcards were generated.")

    clean_quiz = []
    for item in quiz:
        if not isinstance(item, dict):
            continue
        question = item.get("question")
        options = item.get("options")
        correct_index = item.get("correct_index")
        if (
            isinstance(question, str)
            and isinstance(options, list)
            and len(options) >= 2
            and all(isinstance(option, str) for option in options)
            and isinstance(correct_index, int)
            and not isinstance(correct_index, bool)
            and 0 <= correct_index < len(options)
        ):
            clean_quiz.append(
                {
                    "question": question,
                    "options": options,
                    "correct_index": correct_index,
                    "explanation": str(item.get("explanation", "")),
                }
            )

    clean_flashcards = [
        {"front": item["front"], "back": item["back"]}
        for item in flashcards
        if isinstance(item, dict)
        and isinstance(item.get("front"), str)
        and isinstance(item.get("back"), str)
    ]
    if not clean_quiz or not clean_flashcards:
        raise ValueError("The generated quiz or flashcards were incomplete.")
    return {
        "summary": summary,
        "quiz": clean_quiz,
        "flashcards": clean_flashcards,
    }


@app.get("/")
def index():
    with get_db_connection() as connection:
        saved_flashcards = connection.execute(
            "SELECT id, subject, front, back FROM flashcards ORDER BY id DESC LIMIT 50"
        ).fetchall()
    return render_template("index.html", saved_flashcards=saved_flashcards)


@app.post("/generate")
def generate():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(error="Please send subject and notes as JSON fields."), 400
    subject = payload.get("subject")
    notes = payload.get("notes")
    if not isinstance(subject, str) or not isinstance(notes, str):
        return jsonify(error="Please enter both a subject and lecture notes."), 400
    subject = subject.strip()
    notes = notes.strip()
    if not subject or not notes:
        return jsonify(error="Please enter both a subject and lecture notes."), 400
    if len(subject) > 100 or len(notes) > 12000:
        return jsonify(error="Subject must be 100 characters or fewer and notes 12,000 or fewer."), 400

    try:
        if os.environ.get("GEMINI_API_KEY"):
            result = generate_with_gemini(subject, notes)
            result["mode"] = "gemini"
        else:
            result = create_local_study_set(subject, notes)
            result["mode"] = "local"
    except (ValueError, RuntimeError, GeminiAPIError) as error:
        app.logger.exception("Study set generation failed")
        return jsonify(error=f"Study set generation failed: {error}"), 502
    return jsonify(result)


@app.post("/save_flashcard")
def save_flashcard():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(error="Flashcard details must be sent as JSON fields."), 400
    subject = payload.get("subject")
    front = payload.get("front")
    back = payload.get("back")
    if not all(isinstance(value, str) for value in (subject, front, back)):
        return jsonify(error="Subject, front, and back are required."), 400
    subject = subject.strip()
    front = front.strip()
    back = back.strip()
    if not all((subject, front, back)):
        return jsonify(error="Subject, front, and back are required."), 400
    if len(subject) > 100 or len(front) > 12000 or len(back) > 12000:
        return jsonify(error="Flashcard content exceeds the allowed length."), 400

    with get_db_connection() as connection:
        cursor = connection.execute(
            "INSERT INTO flashcards (subject, front, back) VALUES (?, ?, ?)",
            (subject, front, back),
        )
        flashcard_id = cursor.lastrowid
    return jsonify(id=flashcard_id, message="Flashcard saved."), 201


initialize_database()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
