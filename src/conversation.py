"""Fase 11 — SQL percakapan multi-turn.

Pengguna bisa bertanya lanjutan yang mengubah query sebelumnya:
    "Tampilkan nama dan kota semua pelanggan."  →  "Hanya yang dari Bandung."  →  "Urutkan berdasarkan nama."

Dua pendekatan (dibandingkan oleh scripts/eval_conversations.py):

A. GABUNG (condense): model besar menggabungkan pertanyaan sebelumnya + pertanyaan lanjutan
   menjadi SATU pertanyaan utuh ("Show the name and city of customers from 'Bandung', ordered by name."),
   lalu model SQL bekerja seperti biasa. Format masukan model SQL tetap sama dengan data latih.

B. EDIT SQL: model SQL diberi SQL sebelumnya + perintah perubahan, di dalam format prompt yang sama
   ("Question: Previous SQL query: ... Modify it so that: ..."). Format ini tidak pernah dilihat
   model saat training.
"""
from __future__ import annotations

import re

import requests

from inference import NOT_ANSWERABLE, OLLAMA_URL, REWRITE_MODEL, generate_sql

CONDENSE_SYSTEM = (
    "A user is asking a database assistant a series of questions. Combine the PREVIOUS question and the "
    "FOLLOW-UP message into ONE standalone English question about the data in the SQLite database.\n"
    "- Keep everything from the previous question (shown columns, conditions, ordering, limits) unless the "
    "follow-up changes or replaces it.\n"
    "- Keep text values exactly as written (original language and capitalization), in single quotes.\n"
    "- Write numbers as digits ('300 ribu' -> 300000).\n"
    "- Never write SQL.\n"
    f"- If the follow-up cannot be answered from the database, output exactly {NOT_ANSWERABLE}.\n"
    "Output only the combined question."
)
_SHOT_SCHEMA = ("CREATE TABLE dosen (id_dosen INTEGER, nama VARCHAR, fakultas VARCHAR); "
                "CREATE TABLE kelas (id_kelas INTEGER, nama_kelas VARCHAR, id_dosen INTEGER, sks INTEGER)")
CONDENSE_SHOTS = [
    ("Tampilkan nama kelas dan sks semua kelas.", "Yang sksnya 3 saja.",
     "Show the name and sks of all classes whose sks is 3."),
    ("Show the name and sks of all classes whose sks is 3.", "urutkan dari nama kelas",
     "Show the name and sks of all classes whose sks is 3, ordered by class name."),
    ("Ada berapa dosen di fakultas Teknik?", "Kalau fakultas Hukum?",
     "How many lecturers are in the faculty 'Hukum'?"),
    ("Tampilkan nama dosen di fakultas Teknik.", "tampilkan juga nama kelas yang mereka ajar",
     "Show the name of each lecturer in the faculty 'Teknik' and the name of each class they teach."),
]


def condense_question(schema: str, previous: str, followup: str, model: str = REWRITE_MODEL,
                      timeout: float = 180) -> str:
    """Pendekatan A: (pertanyaan sebelumnya, pertanyaan lanjutan) → satu pertanyaan utuh."""
    messages = [{"role": "system", "content": CONDENSE_SYSTEM}]
    for prev, fu, out in CONDENSE_SHOTS:
        messages += [
            {"role": "user", "content": f"Schema:\n{_SHOT_SCHEMA}\n\nPrevious question: {prev}\nFollow-up: {fu}"},
            {"role": "assistant", "content": out},
        ]
    messages.append({"role": "user", "content": f"Schema:\n{schema}\n\nPrevious question: {previous}\nFollow-up: {followup}"})
    resp = requests.post(OLLAMA_URL, timeout=timeout, json={
        "model": model, "messages": messages, "stream": False, "think": False,
        "options": {"temperature": 0, "num_predict": 200},
    })
    resp.raise_for_status()
    out = re.sub(r"<think>.*?</think>", "", resp.json()["message"]["content"], flags=re.S).strip().strip('"').strip()
    if NOT_ANSWERABLE in out:
        return NOT_ANSWERABLE
    return out.splitlines()[0].strip() if out else ""


def edit_question(previous_sql: str, followup: str) -> str:
    """Pendekatan B: SQL sebelumnya + perintah perubahan, dikemas sebagai 'pertanyaan' untuk model SQL."""
    return f"Previous SQL query: {previous_sql}\nModify it so that: {followup}"


def followup_sql(schema: str, followup: str, *, approach: str, model: str,
                 previous_question: str = "", previous_sql: str = "",
                 condense_model: str = REWRITE_MODEL) -> tuple[str, str]:
    """Buat SQL untuk pertanyaan lanjutan. Return (sql, pertanyaan_yang_dikirim_ke_model_SQL).

    approach "condense" (A) butuh previous_question; approach "edit" (B) butuh previous_sql.
    Kalau pendekatan A menilai pertanyaan tidak relevan, sql = "" dan pertanyaan = NOT_ANSWERABLE.
    """
    if approach == "condense":
        q = condense_question(schema, previous_question, followup, model=condense_model)
        if q == NOT_ANSWERABLE or not q:
            return "", NOT_ANSWERABLE
    elif approach == "edit":
        q = edit_question(previous_sql, followup)
    else:
        raise ValueError(f"pendekatan tidak dikenal: {approach}")
    sql, _ = generate_sql(schema, q, model=model)
    return sql, q
