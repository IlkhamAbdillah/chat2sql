"""Membuat database e-commerce Indonesia untuk studi kasus (Fase 7) dan demo (Fase 9).

Tiga tabel:
    pelanggan (id_pelanggan, nama, email, jenis_kelamin, kota, provinsi, tanggal_daftar)
    barang    (id_barang, nama_barang, kategori, harga, stok)
    transaksi (id_transaksi, id_pelanggan, id_barang, jumlah, total_harga,
               tanggal, metode_pembayaran, status)

Datanya acak tetapi DETERMINISTIK (seed tetap), jadi file yang dihasilkan
selalu sama. Jalankan:
    python src/ecommerce_db.py            → membuat eval/ecommerce.db
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from faker import Faker

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "eval" / "ecommerce.db"

SCHEMA = """
CREATE TABLE pelanggan (
    id_pelanggan   INTEGER PRIMARY KEY,
    nama           VARCHAR,
    email          VARCHAR,
    jenis_kelamin  VARCHAR,   -- 'L' atau 'P'
    kota           VARCHAR,
    provinsi       VARCHAR,
    tanggal_daftar DATE
);
CREATE TABLE barang (
    id_barang   INTEGER PRIMARY KEY,
    nama_barang VARCHAR,
    kategori    VARCHAR,
    harga       INTEGER,      -- rupiah
    stok        INTEGER
);
CREATE TABLE transaksi (
    id_transaksi      INTEGER PRIMARY KEY,
    id_pelanggan      INTEGER REFERENCES pelanggan(id_pelanggan),
    id_barang         INTEGER REFERENCES barang(id_barang),
    jumlah            INTEGER,
    total_harga       INTEGER,  -- rupiah = jumlah × harga
    tanggal           DATE,
    metode_pembayaran VARCHAR,  -- 'Transfer Bank', 'E-Wallet', 'COD', 'Kartu Kredit'
    status            VARCHAR   -- 'Selesai', 'Dikirim', 'Dibatalkan'
);
"""

KOTA = [  # (kota, provinsi, bobot kemunculan)
    ("Jakarta", "DKI Jakarta", 10), ("Surabaya", "Jawa Timur", 7), ("Bandung", "Jawa Barat", 7),
    ("Medan", "Sumatera Utara", 5), ("Semarang", "Jawa Tengah", 4), ("Makassar", "Sulawesi Selatan", 4),
    ("Yogyakarta", "DI Yogyakarta", 4), ("Denpasar", "Bali", 3), ("Malang", "Jawa Timur", 3),
    ("Palembang", "Sumatera Selatan", 3), ("Bekasi", "Jawa Barat", 3), ("Balikpapan", "Kalimantan Timur", 2),
]

BARANG = {  # kategori: [(nama_barang, harga_rupiah)]
    "Elektronik": [
        ("Smartphone Galaxy A55", 5_499_000), ("Laptop IdeaPad Slim 3", 7_899_000),
        ("Earbuds Bluetooth TWS", 349_000), ("Smart TV LED 43 inch", 3_799_000),
        ("Power Bank 20000 mAh", 289_000), ("Kipas Angin Berdiri", 425_000),
        ("Rice Cooker Digital 1.8L", 689_000),
    ],
    "Fashion": [
        ("Kemeja Batik Pria", 245_000), ("Gamis Wanita Premium", 389_000),
        ("Sepatu Sneakers Lokal", 459_000), ("Hijab Voal Motif", 85_000),
        ("Kaos Polos Cotton Combed", 69_000), ("Tas Ransel Kanvas", 199_000),
    ],
    "Makanan & Minuman": [
        ("Kopi Arabika Gayo 250g", 95_000), ("Keripik Tempe Malang", 25_000),
        ("Sambal Bawang Botol", 35_000), ("Teh Hijau Celup isi 25", 18_000),
        ("Madu Hutan Asli 500ml", 125_000), ("Rendang Kemasan Kaleng", 65_000),
    ],
    "Kesehatan & Kecantikan": [
        ("Serum Wajah Niacinamide", 89_000), ("Sunscreen SPF 50", 75_000),
        ("Minyak Kayu Putih 120ml", 42_000), ("Masker Medis isi 50", 30_000),
        ("Vitamin C 1000mg isi 30", 110_000),
    ],
    "Rumah Tangga": [
        ("Set Panci Anti Lengket", 549_000), ("Sprei Katun King Size", 279_000),
        ("Rak Sepatu Susun 5", 159_000), ("Dispenser Air Galon", 1_150_000),
        ("Lampu LED 12 Watt", 45_000), ("Tikar Lipat Jumbo", 99_000),
    ],
}

METODE = [("Transfer Bank", 35), ("E-Wallet", 35), ("COD", 20), ("Kartu Kredit", 10)]
STATUS = [("Selesai", 80), ("Dikirim", 12), ("Dibatalkan", 8)]


def _pick(rng: random.Random, items):
    return rng.choices([i[0] for i in items], weights=[i[-1] for i in items])[0]


def create_ecommerce_db(path: str | Path = DEFAULT_PATH, n_pelanggan: int = 60,
                        n_transaksi: int = 400, seed: int = 2026) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    rng = random.Random(seed)
    fake = Faker("id_ID")
    fake.seed_instance(seed)

    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)

    # --- pelanggan ---
    used_names = set()
    for i in range(1, n_pelanggan + 1):
        jk = rng.choice("LP")
        while True:
            # nama depan + nama belakang sesuai jenis kelamin (tanpa gelar)
            if jk == "L":
                nama = f"{fake.first_name_male()} {fake.last_name_male()}"
            else:
                nama = f"{fake.first_name_female()} {fake.last_name_female()}"
            if nama not in used_names:
                used_names.add(nama)
                break
        kota = rng.choices(KOTA, weights=[k[2] for k in KOTA])[0]
        email = nama.lower().replace(" ", ".") + f"{rng.randint(1, 99)}@" + rng.choice(["gmail.com", "yahoo.co.id", "outlook.com"])
        daftar = date(2024, 1, 1) + timedelta(days=rng.randint(0, 600))
        conn.execute("INSERT INTO pelanggan VALUES (?,?,?,?,?,?,?)",
                     (i, nama, email, jk, kota[0], kota[1], daftar.isoformat()))

    # --- barang ---
    barang = []
    for kategori, items in BARANG.items():
        for nama_barang, harga in items:
            barang.append((len(barang) + 1, nama_barang, kategori, harga, rng.randint(0, 150)))
    conn.executemany("INSERT INTO barang VALUES (?,?,?,?,?)", barang)

    # --- transaksi (Januari 2025 – November 2026) ---
    # Barang murah lebih sering dibeli, dan dalam jumlah lebih banyak.
    weights = [1 / (b[3] ** 0.35) for b in barang]
    loyal = rng.sample(range(1, n_pelanggan + 1), 12)   # sebagian pelanggan lebih sering belanja
    for t in range(1, n_transaksi + 1):
        id_pel = rng.choice(loyal) if rng.random() < 0.4 else rng.randint(1, n_pelanggan)
        b = rng.choices(barang, weights=weights)[0]
        jumlah = rng.choices([1, 2, 3, 4, 5], weights=[50, 25, 12, 8, 5])[0] if b[3] < 500_000 else 1
        tgl = date(2025, 1, 1) + timedelta(days=rng.randint(0, 698))
        conn.execute("INSERT INTO transaksi VALUES (?,?,?,?,?,?,?,?)",
                     (t, id_pel, b[0], jumlah, jumlah * b[3], tgl.isoformat(),
                      _pick(rng, METODE), _pick(rng, STATUS)))

    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    p = create_ecommerce_db()
    conn = sqlite3.connect(p)
    for t in ["pelanggan", "barang", "transaksi"]:
        print(f"{t:10s}: {conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]} baris")
        for row in conn.execute(f"SELECT * FROM {t} LIMIT 3"):
            print("   ", row)
    print("Tersimpan:", p)
