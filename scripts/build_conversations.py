"""Fase 11 — Membuat eval/conversations.jsonl: skenario percakapan multi-turn.

Setiap percakapan berisi 2–3 giliran. Giliran pertama adalah pertanyaan biasa,
giliran berikutnya adalah pertanyaan LANJUTAN yang mengubah query sebelumnya
("Hanya yang dari Bandung", "Urutkan dari yang termahal", "Kalau Surabaya?").
Setiap giliran punya SQL gold yang menjawab pertanyaan secara utuh.

Aturan menulis: sebutkan kolom yang ingin ditampilkan, dan setiap giliran lanjutan
MEMPERTAHANKAN kolom & kondisi sebelumnya kecuali diminta diubah.

    python scripts/build_conversations.py
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from anime_db import DEFAULT_PATH as ANIME_DB, create_anime_db  # noqa: E402
from ecommerce_db import DEFAULT_PATH as ECOMMERCE_DB, create_ecommerce_db  # noqa: E402

EC, AN = "ecommerce", "anime"
DB_PATHS = {EC: ECOMMERCE_DB, AN: ANIME_DB}

CONVERSATIONS = [
    # ------------------------------------------------------------------ e-commerce
    (EC, [
        ("Tampilkan nama dan kota semua pelanggan.", "SELECT nama, kota FROM pelanggan"),
        ("Hanya yang dari Bandung.", "SELECT nama, kota FROM pelanggan WHERE kota = 'Bandung'"),
        ("Urutkan berdasarkan nama.", "SELECT nama, kota FROM pelanggan WHERE kota = 'Bandung' ORDER BY nama"),
    ]),
    (EC, [
        ("Berapa total pendapatan dari transaksi berstatus Selesai?",
         "SELECT SUM(total_harga) FROM transaksi WHERE status = 'Selesai'"),
        ("Kalau yang statusnya Dibatalkan?", "SELECT SUM(total_harga) FROM transaksi WHERE status = 'Dibatalkan'"),
    ]),
    (EC, [
        ("Tampilkan nama dan harga 5 barang termahal.",
         "SELECT nama_barang, harga FROM barang ORDER BY harga DESC LIMIT 5"),
        ("Hanya dari kategori Elektronik.",
         "SELECT nama_barang, harga FROM barang WHERE kategori = 'Elektronik' ORDER BY harga DESC LIMIT 5"),
        ("Tampilkan juga stoknya.",
         "SELECT nama_barang, harga, stok FROM barang WHERE kategori = 'Elektronik' ORDER BY harga DESC LIMIT 5"),
    ]),
    (EC, [
        ("Ada berapa pelanggan yang tinggal di Jakarta?", "SELECT COUNT(*) FROM pelanggan WHERE kota = 'Jakarta'"),
        ("Kalau di Surabaya?", "SELECT COUNT(*) FROM pelanggan WHERE kota = 'Surabaya'"),
    ]),
    (EC, [
        ("Tampilkan jumlah transaksi untuk setiap metode pembayaran.",
         "SELECT metode_pembayaran, COUNT(*) FROM transaksi GROUP BY metode_pembayaran"),
        ("Hanya hitung transaksi yang berstatus Selesai.",
         "SELECT metode_pembayaran, COUNT(*) FROM transaksi WHERE status = 'Selesai' GROUP BY metode_pembayaran"),
    ]),
    (EC, [
        ("Tampilkan nama dan total belanja 5 pelanggan dengan total belanja terbesar.",
         "SELECT p.nama, SUM(t.total_harga) FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
         "GROUP BY p.id_pelanggan ORDER BY SUM(t.total_harga) DESC LIMIT 5"),
        ("Hanya pelanggan yang tinggal di Jakarta.",
         "SELECT p.nama, SUM(t.total_harga) FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
         "WHERE p.kota = 'Jakarta' GROUP BY p.id_pelanggan ORDER BY SUM(t.total_harga) DESC LIMIT 5"),
    ]),
    (EC, [
        ("Tampilkan nama dan harga barang di kategori Fashion.",
         "SELECT nama_barang, harga FROM barang WHERE kategori = 'Fashion'"),
        ("Yang harganya di bawah 300 ribu saja.",
         "SELECT nama_barang, harga FROM barang WHERE kategori = 'Fashion' AND harga < 300000"),
    ]),
    (EC, [
        ("Tampilkan rata-rata harga barang untuk setiap kategori.",
         "SELECT kategori, AVG(harga) FROM barang GROUP BY kategori"),
        ("Urutkan dari rata-rata yang paling mahal.",
         "SELECT kategori, AVG(harga) FROM barang GROUP BY kategori ORDER BY AVG(harga) DESC"),
        ("Ambil 2 teratas saja.",
         "SELECT kategori, AVG(harga) FROM barang GROUP BY kategori ORDER BY AVG(harga) DESC LIMIT 2"),
    ]),
    # ------------------------------------------------------------------ anime
    (AN, [
        ("Tampilkan judul dan skor semua anime.", "SELECT judul, skor FROM anime"),
        ("Hanya yang bergenre Action.", "SELECT judul, skor FROM anime WHERE genre = 'Action'"),
        ("Urutkan dari skor tertinggi.", "SELECT judul, skor FROM anime WHERE genre = 'Action' ORDER BY skor DESC"),
    ]),
    (AN, [
        ("Tampilkan judul anime buatan studio Madhouse.",
         "SELECT a.judul FROM anime AS a JOIN studio AS s ON a.id_studio = s.id_studio WHERE s.nama_studio = 'Madhouse'"),
        ("Kalau buatan Kyoto Animation?",
         "SELECT a.judul FROM anime AS a JOIN studio AS s ON a.id_studio = s.id_studio "
         "WHERE s.nama_studio = 'Kyoto Animation'"),
    ]),
    (AN, [
        ("Tampilkan judul anime yang status tontonannya Selesai.",
         "SELECT a.judul FROM anime AS a JOIN tontonan AS t ON a.id_anime = t.id_anime WHERE t.status = 'Selesai'"),
        ("Tampilkan juga rating pribadinya.",
         "SELECT a.judul, t.rating_pribadi FROM anime AS a JOIN tontonan AS t ON a.id_anime = t.id_anime "
         "WHERE t.status = 'Selesai'"),
        ("Hanya yang rating pribadinya 9 ke atas.",
         "SELECT a.judul, t.rating_pribadi FROM anime AS a JOIN tontonan AS t ON a.id_anime = t.id_anime "
         "WHERE t.status = 'Selesai' AND t.rating_pribadi >= 9"),
    ]),
    (AN, [
        ("Ada berapa anime yang dirilis setelah tahun 2015?", "SELECT COUNT(*) FROM anime WHERE tahun_rilis > 2015"),
        ("Tampilkan judulnya.", "SELECT judul FROM anime WHERE tahun_rilis > 2015"),
    ]),
    (AN, [
        ("Tampilkan nama semua karakter di anime Jujutsu Kaisen.",
         "SELECT k.nama FROM karakter AS k JOIN anime AS a ON k.id_anime = a.id_anime WHERE a.judul = 'Jujutsu Kaisen'"),
        ("Hanya yang perannya Pendukung.",
         "SELECT k.nama FROM karakter AS k JOIN anime AS a ON k.id_anime = a.id_anime "
         "WHERE a.judul = 'Jujutsu Kaisen' AND k.peran = 'Pendukung'"),
    ]),
    (AN, [
        ("Tampilkan nama setiap studio beserta jumlah animenya.",
         "SELECT s.nama_studio, COUNT(*) FROM studio AS s JOIN anime AS a ON s.id_studio = a.id_studio "
         "GROUP BY s.id_studio"),
        ("Hanya studio yang punya lebih dari 2 anime.",
         "SELECT s.nama_studio, COUNT(*) FROM studio AS s JOIN anime AS a ON s.id_studio = a.id_studio "
         "GROUP BY s.id_studio HAVING COUNT(*) > 2"),
    ]),
    (AN, [
        ("Anime apa yang jumlah episodenya paling banyak?",
         "SELECT judul FROM anime ORDER BY jumlah_episode DESC LIMIT 1"),
        ("Tampilkan 3 teratas beserta jumlah episodenya.",
         "SELECT judul, jumlah_episode FROM anime ORDER BY jumlah_episode DESC LIMIT 3"),
    ]),
]


def main():
    for db, path in [(EC, ECOMMERCE_DB), (AN, ANIME_DB)]:
        if not Path(path).exists():
            (create_ecommerce_db if db == EC else create_anime_db)()
    rows = []
    for i, (db, turns) in enumerate(CONVERSATIONS, 1):
        conn = sqlite3.connect(DB_PATHS[db])
        for q, sql in turns:
            res = conn.execute(sql).fetchall()     # gold harus bisa dijalankan dan tidak kosong
            assert res and res != [(None,)], f"gold kosong: {sql}"
        conn.close()
        rows.append({"id": i, "db": db, "turns": [{"question": q, "answer": a} for q, a in turns]})
    out = ROOT / "eval" / "conversations.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    n_turns = sum(len(r["turns"]) for r in rows)
    print(f"Tersimpan: {out} ({len(rows)} percakapan, {n_turns} giliran, "
          f"{n_turns - len(rows)} di antaranya pertanyaan lanjutan)")


if __name__ == "__main__":
    main()
