"""Template prompt tunggal untuk proyek Chat2SQL.

PENTING: file ini adalah SATU-SATUNYA tempat prompt didefinisikan.
Training (Colab), evaluasi, Modelfile Ollama, dan demo Gradio harus
memakai fungsi di sini. Kalau prompt-nya berbeda-beda, model yang bagus
saat training bisa terlihat "bodoh" saat dipakai.
"""

SYSTEM = (
    "You are a SQL expert. Given the database schema, write one SQLite query "
    "that answers the question. Output only the SQL."
)


def build_user_content(schema: str, question: str) -> str:
    """Isi pesan 'user': skema tabel + pertanyaan."""
    return f"Schema:\n{schema}\n\nQuestion: {question}"


def build_messages(schema: str, question: str, answer: str | None = None) -> list[dict]:
    """Buat daftar pesan format chat.

    - Saat training: isi `answer` dengan SQL gold → model belajar menjawabnya.
    - Saat inference: biarkan `answer=None` → model yang menulis jawabannya.
    """
    msgs = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": build_user_content(schema, question)},
    ]
    if answer is not None:
        msgs.append({"role": "assistant", "content": answer})
    return msgs


if __name__ == "__main__":
    # Coba jalankan: python src/prompt.py
    for m in build_messages(
        "CREATE TABLE head (age INTEGER)",
        "How many heads of the departments are older than 56 ?",
        "SELECT COUNT(*) FROM head WHERE age > 56",
    ):
        print(f"[{m['role']}]\n{m['content']}\n")
