"""Database contoh kedua untuk demo Fase 9: koleksi anime + daftar tontonan pribadi.

Tujuannya menunjukkan bahwa model tidak terikat ke satu database: cukup berikan
skemanya, model bisa membuat query untuk database apa pun.
Skor dan data tontonan bersifat ilustrasi (bukan data resmi).

    python src/anime_db.py          → app/databases/anime.db
"""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "app" / "databases" / "anime.db"

STUDIO = [  # id_studio, nama_studio, tahun_berdiri
    (1, "Bones", 1998), (2, "Wit Studio", 2012), (3, "MAPPA", 2011), (4, "ufotable", 2000),
    (5, "Kyoto Animation", 1981), (6, "A-1 Pictures", 2005), (7, "Madhouse", 1972),
    (8, "Sunrise", 1972), (9, "White Fox", 2007), (10, "CloverWorks", 2018), (11, "Doga Kobo", 1973),
]

ANIME = [  # id_anime, judul, tahun_rilis, jumlah_episode, skor, genre, id_studio
    (1, "Fullmetal Alchemist: Brotherhood", 2009, 64, 9.1, "Action", 1),
    (2, "Steins;Gate", 2011, 24, 9.0, "Sci-Fi", 9),
    (3, "Attack on Titan", 2013, 25, 8.5, "Action", 2),
    (4, "Mob Psycho 100", 2016, 12, 8.5, "Comedy", 1),
    (5, "My Hero Academia", 2016, 13, 7.9, "Action", 1),
    (6, "Your Lie in April", 2014, 22, 8.6, "Drama", 6),
    (7, "Kaguya-sama: Love Is War", 2019, 12, 8.4, "Romance", 6),
    (8, "Demon Slayer", 2019, 26, 8.5, "Action", 4),
    (9, "Fate/Zero", 2011, 13, 8.3, "Fantasy", 4),
    (10, "Jujutsu Kaisen", 2020, 24, 8.6, "Action", 3),
    (11, "Chainsaw Man", 2022, 12, 8.5, "Action", 3),
    (12, "Vinland Saga", 2019, 24, 8.8, "Action", 2),
    (13, "Violet Evergarden", 2018, 13, 8.7, "Drama", 5),
    (14, "Hyouka", 2012, 22, 8.1, "Mystery", 5),
    (15, "Frieren: Beyond Journey's End", 2023, 28, 9.3, "Fantasy", 7),
    (16, "One Punch Man", 2015, 12, 8.5, "Comedy", 7),
    (17, "Death Note", 2006, 37, 8.6, "Mystery", 7),
    (18, "Cowboy Bebop", 1998, 26, 8.8, "Sci-Fi", 8),
    (19, "Code Geass", 2006, 25, 8.7, "Sci-Fi", 8),
    (20, "Bocchi the Rock!", 2022, 12, 8.8, "Comedy", 10),
    (21, "Oshi no Ko", 2023, 11, 8.6, "Drama", 11),
]

KARAKTER = [  # id_karakter, nama, id_anime, peran
    (1, "Edward Elric", 1, "Utama"), (2, "Alphonse Elric", 1, "Utama"), (3, "Roy Mustang", 1, "Pendukung"),
    (4, "Rintarou Okabe", 2, "Utama"), (5, "Kurisu Makise", 2, "Utama"),
    (6, "Eren Yeager", 3, "Utama"), (7, "Mikasa Ackerman", 3, "Utama"), (8, "Levi", 3, "Pendukung"),
    (9, "Shigeo Kageyama", 4, "Utama"), (10, "Arataka Reigen", 4, "Pendukung"),
    (11, "Izuku Midoriya", 5, "Utama"), (12, "All Might", 5, "Pendukung"),
    (13, "Kousei Arima", 6, "Utama"), (14, "Kaori Miyazono", 6, "Utama"),
    (15, "Kaguya Shinomiya", 7, "Utama"), (16, "Miyuki Shirogane", 7, "Utama"),
    (17, "Tanjiro Kamado", 8, "Utama"), (18, "Nezuko Kamado", 8, "Utama"), (19, "Zenitsu Agatsuma", 8, "Pendukung"),
    (20, "Kiritsugu Emiya", 9, "Utama"),
    (21, "Yuji Itadori", 10, "Utama"), (22, "Satoru Gojo", 10, "Pendukung"), (23, "Megumi Fushiguro", 10, "Pendukung"),
    (24, "Denji", 11, "Utama"), (25, "Power", 11, "Pendukung"), (26, "Makima", 11, "Pendukung"),
    (27, "Thorfinn", 12, "Utama"), (28, "Askeladd", 12, "Pendukung"),
    (29, "Violet Evergarden", 13, "Utama"),
    (30, "Houtarou Oreki", 14, "Utama"), (31, "Eru Chitanda", 14, "Utama"),
    (32, "Frieren", 15, "Utama"), (33, "Fern", 15, "Pendukung"), (34, "Himmel", 15, "Pendukung"),
    (35, "Saitama", 16, "Utama"), (36, "Genos", 16, "Pendukung"),
    (37, "Light Yagami", 17, "Utama"), (38, "L", 17, "Utama"),
    (39, "Spike Spiegel", 18, "Utama"), (40, "Faye Valentine", 18, "Pendukung"),
    (41, "Lelouch Lamperouge", 19, "Utama"),
    (42, "Hitori Gotou", 20, "Utama"), (43, "Nijika Ijichi", 20, "Pendukung"),
    (44, "Aqua Hoshino", 21, "Utama"), (45, "Ai Hoshino", 21, "Pendukung"),
]

TONTONAN = [  # id_tontonan, id_anime, status, episode_ditonton, rating_pribadi, tanggal_selesai
    (1, 1, "Selesai", 64, 10, "2024-02-11"), (2, 2, "Selesai", 24, 9, "2024-03-30"),
    (3, 3, "Selesai", 25, 9, "2024-05-02"), (4, 8, "Selesai", 26, 8, "2024-06-15"),
    (5, 10, "Selesai", 24, 9, "2024-08-20"), (6, 11, "Selesai", 12, 8, "2024-09-07"),
    (7, 13, "Selesai", 13, 10, "2024-11-23"), (8, 16, "Selesai", 12, 7, "2025-01-05"),
    (9, 17, "Selesai", 37, 9, "2025-02-18"), (10, 20, "Selesai", 12, 9, "2025-04-12"),
    (11, 15, "Sedang Ditonton", 17, None, None), (12, 12, "Sedang Ditonton", 9, None, None),
    (13, 4, "Sedang Ditonton", 5, None, None), (14, 7, "Berhenti", 4, 5, None),
    (15, 18, "Rencana", 0, None, None), (16, 19, "Rencana", 0, None, None), (17, 21, "Rencana", 0, None, None),
]


def create_anime_db(path: Path | str = DEFAULT_PATH) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE studio (id_studio INTEGER PRIMARY KEY, nama_studio VARCHAR, tahun_berdiri INTEGER);
        CREATE TABLE anime (id_anime INTEGER PRIMARY KEY, judul VARCHAR, tahun_rilis INTEGER,
                            jumlah_episode INTEGER, skor REAL, genre VARCHAR, id_studio INTEGER);
        CREATE TABLE karakter (id_karakter INTEGER PRIMARY KEY, nama VARCHAR, id_anime INTEGER, peran VARCHAR);
        CREATE TABLE tontonan (id_tontonan INTEGER PRIMARY KEY, id_anime INTEGER, status VARCHAR,
                               episode_ditonton INTEGER, rating_pribadi INTEGER, tanggal_selesai DATE);
    """)
    conn.executemany("INSERT INTO studio VALUES (?,?,?)", STUDIO)
    conn.executemany("INSERT INTO anime VALUES (?,?,?,?,?,?,?)", ANIME)
    conn.executemany("INSERT INTO karakter VALUES (?,?,?,?)", KARAKTER)
    conn.executemany("INSERT INTO tontonan VALUES (?,?,?,?,?,?)", TONTONAN)
    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    print("Tersimpan:", create_anime_db())
