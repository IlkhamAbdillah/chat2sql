"""Membuat eval/indo_questions.jsonl: 40 soal uji untuk database e-commerce Indonesia.

Setiap soal punya:
  - question    : pertanyaan bahasa Indonesia (yang diuji)
  - question_en : terjemahan bahasa Inggris (pembanding: apakah kesulitannya karena BAHASA atau karena SKEMA?)
  - answer      : SQL gold
  - level       : mudah / sedang / sulit

Aturan menulis soal: sebutkan dengan jelas kolom apa yang ingin ditampilkan,
supaya jawaban yang benar tidak dinilai salah hanya karena menambah/kurang kolom.

    python scripts/build_indo_questions.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

Q = [
    # ------------------------------------------------------------------ MUDAH (1 tabel)
    ("mudah", "Ada berapa pelanggan yang tinggal di Jakarta?",
     "How many customers live in Jakarta?",
     "SELECT COUNT(*) FROM pelanggan WHERE kota = 'Jakarta'"),
    ("mudah", "Tampilkan nama dan email semua pelanggan dari Medan.",
     "Show the name and email of all customers from Medan.",
     "SELECT nama, email FROM pelanggan WHERE kota = 'Medan'"),
    ("mudah", "Berapa harga Kopi Arabika Gayo 250g?",
     "What is the price of Kopi Arabika Gayo 250g?",
     "SELECT harga FROM barang WHERE nama_barang = 'Kopi Arabika Gayo 250g'"),
    ("mudah", "Tampilkan nama barang di kategori Elektronik yang harganya di atas 1 juta rupiah.",
     "Show the names of items in the Elektronik category priced above 1,000,000 rupiah.",
     "SELECT nama_barang FROM barang WHERE kategori = 'Elektronik' AND harga > 1000000"),
    ("mudah", "Ada berapa transaksi yang berstatus Dibatalkan?",
     "How many transactions have the status Dibatalkan?",
     "SELECT COUNT(*) FROM transaksi WHERE status = 'Dibatalkan'"),
    ("mudah", "Tampilkan nama barang yang stoknya kurang dari 10.",
     "Show the names of items with stock less than 10.",
     "SELECT nama_barang FROM barang WHERE stok < 10"),
    ("mudah", "Berapa jumlah pelanggan dengan jenis kelamin P?",
     "How many customers have gender P?",
     "SELECT COUNT(*) FROM pelanggan WHERE jenis_kelamin = 'P'"),
    ("mudah", "Apa nama barang yang paling murah?",
     "What is the name of the cheapest item?",
     "SELECT nama_barang FROM barang ORDER BY harga ASC LIMIT 1"),
    ("mudah", "Tampilkan semua kategori barang yang ada tanpa duplikat.",
     "Show all distinct item categories.",
     "SELECT DISTINCT kategori FROM barang"),
    ("mudah", "Berapa banyak transaksi yang dibayar dengan metode COD?",
     "How many transactions were paid using COD?",
     "SELECT COUNT(*) FROM transaksi WHERE metode_pembayaran = 'COD'"),
    ("mudah", "Tampilkan nama pelanggan yang mendaftar pada tahun 2025.",
     "Show the names of customers who registered in 2025.",
     "SELECT nama FROM pelanggan WHERE tanggal_daftar LIKE '2025%'"),
    ("mudah", "Tampilkan nama dan harga 3 barang termahal.",
     "Show the name and price of the 3 most expensive items.",
     "SELECT nama_barang, harga FROM barang ORDER BY harga DESC LIMIT 3"),
    ("mudah", "Ada berapa jenis barang di kategori Fashion?",
     "How many items are in the Fashion category?",
     "SELECT COUNT(*) FROM barang WHERE kategori = 'Fashion'"),
    ("mudah", "Tampilkan nama dan kota pelanggan yang memakai email gmail.com.",
     "Show the name and city of customers who use a gmail.com email.",
     "SELECT nama, kota FROM pelanggan WHERE email LIKE '%gmail.com'"),

    # ------------------------------------------------------------------ SEDANG (agregasi, GROUP BY)
    ("sedang", "Berapa total pendapatan dari semua transaksi yang berstatus Selesai?",
     "What is the total revenue from all transactions with status Selesai?",
     "SELECT SUM(total_harga) FROM transaksi WHERE status = 'Selesai'"),
    ("sedang", "Berapa rata-rata harga barang di kategori Kesehatan & Kecantikan?",
     "What is the average price of items in the Kesehatan & Kecantikan category?",
     "SELECT AVG(harga) FROM barang WHERE kategori = 'Kesehatan & Kecantikan'"),
    ("sedang", "Tampilkan setiap kota beserta jumlah pelanggannya.",
     "Show each city and its number of customers.",
     "SELECT kota, COUNT(*) FROM pelanggan GROUP BY kota"),
    ("sedang", "Tampilkan jumlah transaksi untuk setiap metode pembayaran.",
     "Show the number of transactions for each payment method.",
     "SELECT metode_pembayaran, COUNT(*) FROM transaksi GROUP BY metode_pembayaran"),
    ("sedang", "Kota mana yang memiliki pelanggan paling banyak?",
     "Which city has the most customers?",
     "SELECT kota FROM pelanggan GROUP BY kota ORDER BY COUNT(*) DESC LIMIT 1"),
    ("sedang", "Berapa total nilai semua transaksi pada tahun 2025?",
     "What is the total value of all transactions in 2025?",
     "SELECT SUM(total_harga) FROM transaksi WHERE tanggal LIKE '2025%'"),
    ("sedang", "Ada berapa transaksi pada bulan Maret 2026?",
     "How many transactions were made in March 2026?",
     "SELECT COUNT(*) FROM transaksi WHERE tanggal LIKE '2026-03%'"),
    ("sedang", "Tampilkan harga tertinggi dan harga terendah di setiap kategori barang.",
     "Show the highest and lowest price in each item category.",
     "SELECT kategori, MAX(harga), MIN(harga) FROM barang GROUP BY kategori"),
    ("sedang", "Berapa total unit barang yang terjual pada transaksi berstatus Selesai?",
     "How many units were sold in transactions with status Selesai?",
     "SELECT SUM(jumlah) FROM transaksi WHERE status = 'Selesai'"),
    ("sedang", "Kategori apa saja yang rata-rata harga barangnya di atas 300 ribu rupiah?",
     "Which categories have an average item price above 300,000 rupiah?",
     "SELECT kategori FROM barang GROUP BY kategori HAVING AVG(harga) > 300000"),
    ("sedang", "Tampilkan id transaksi dan total harga dari transaksi yang nilainya di atas 5 juta rupiah.",
     "Show the transaction id and total price of transactions worth more than 5,000,000 rupiah.",
     "SELECT id_transaksi, total_harga FROM transaksi WHERE total_harga > 5000000"),
    ("sedang", "Ada berapa pelanggan berbeda yang pernah melakukan transaksi?",
     "How many different customers have made a transaction?",
     "SELECT COUNT(DISTINCT id_pelanggan) FROM transaksi"),
    ("sedang", "Berapa nilai total stok barang kategori Rumah Tangga (harga dikali stok)?",
     "What is the total stock value (price times stock) of items in the Rumah Tangga category?",
     "SELECT SUM(harga * stok) FROM barang WHERE kategori = 'Rumah Tangga'"),

    # ------------------------------------------------------------------ SULIT (JOIN, subquery)
    ("sulit", "Tampilkan nama pelanggan yang pernah membeli Laptop IdeaPad Slim 3.",
     "Show the names of customers who bought Laptop IdeaPad Slim 3.",
     "SELECT DISTINCT p.nama FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "JOIN barang AS b ON t.id_barang = b.id_barang WHERE b.nama_barang = 'Laptop IdeaPad Slim 3'"),
    ("sulit", "Siapa 5 pelanggan dengan total belanja terbesar? Tampilkan nama dan total belanjanya.",
     "Who are the 5 customers with the largest total spending? Show their name and total spending.",
     "SELECT p.nama, SUM(t.total_harga) FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "GROUP BY p.id_pelanggan ORDER BY SUM(t.total_harga) DESC LIMIT 5"),
    ("sulit", "Tampilkan setiap kategori barang beserta total nilai transaksinya.",
     "Show each item category and its total transaction value.",
     "SELECT b.kategori, SUM(t.total_harga) FROM transaksi AS t JOIN barang AS b ON t.id_barang = b.id_barang "
     "GROUP BY b.kategori"),
    ("sulit", "Barang apa yang paling banyak terjual berdasarkan jumlah unit?",
     "Which item sold the most units?",
     "SELECT b.nama_barang FROM transaksi AS t JOIN barang AS b ON t.id_barang = b.id_barang "
     "GROUP BY b.id_barang ORDER BY SUM(t.jumlah) DESC LIMIT 1"),
    ("sulit", "Tampilkan nama pelanggan dari Bandung yang pernah membayar dengan E-Wallet.",
     "Show the names of customers from Bandung who have paid with E-Wallet.",
     "SELECT DISTINCT p.nama FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "WHERE p.kota = 'Bandung' AND t.metode_pembayaran = 'E-Wallet'"),
    ("sulit", "Berapa total belanja semua pelanggan yang tinggal di Jakarta?",
     "What is the total spending of all customers who live in Jakarta?",
     "SELECT SUM(t.total_harga) FROM transaksi AS t JOIN pelanggan AS p ON t.id_pelanggan = p.id_pelanggan "
     "WHERE p.kota = 'Jakarta'"),
    ("sulit", "Tampilkan nama pelanggan yang belum pernah melakukan transaksi.",
     "Show the names of customers who have never made a transaction.",
     "SELECT nama FROM pelanggan WHERE id_pelanggan NOT IN (SELECT id_pelanggan FROM transaksi)"),
    ("sulit", "Tampilkan setiap provinsi beserta jumlah transaksi dari pelanggan di provinsi tersebut.",
     "Show each province and the number of transactions made by customers in that province.",
     "SELECT p.provinsi, COUNT(*) FROM transaksi AS t JOIN pelanggan AS p ON t.id_pelanggan = p.id_pelanggan "
     "GROUP BY p.provinsi"),
    ("sulit", "Siapa pelanggan yang paling sering bertransaksi? Tampilkan nama dan jumlah transaksinya.",
     "Which customer made the most transactions? Show their name and number of transactions.",
     "SELECT p.nama, COUNT(*) FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "GROUP BY p.id_pelanggan ORDER BY COUNT(*) DESC LIMIT 1"),
    ("sulit", "Tampilkan nama pelanggan yang total belanjanya lebih dari 10 juta rupiah.",
     "Show the names of customers whose total spending is more than 10,000,000 rupiah.",
     "SELECT p.nama FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "GROUP BY p.id_pelanggan HAVING SUM(t.total_harga) > 10000000"),
    ("sulit", "Tampilkan setiap kategori barang beserta jumlah transaksi yang berstatus Dibatalkan.",
     "Show each item category and the number of transactions with status Dibatalkan.",
     "SELECT b.kategori, COUNT(*) FROM transaksi AS t JOIN barang AS b ON t.id_barang = b.id_barang "
     "WHERE t.status = 'Dibatalkan' GROUP BY b.kategori"),
    ("sulit", "Tampilkan nama pelanggan berjenis kelamin P yang pernah membeli barang kategori Fashion.",
     "Show the names of customers with gender P who bought items in the Fashion category.",
     "SELECT DISTINCT p.nama FROM pelanggan AS p JOIN transaksi AS t ON p.id_pelanggan = t.id_pelanggan "
     "JOIN barang AS b ON t.id_barang = b.id_barang WHERE p.jenis_kelamin = 'P' AND b.kategori = 'Fashion'"),
    ("sulit", "Tampilkan nama barang yang belum pernah dibeli oleh pelanggan dari Medan.",
     "Show the names of items that have never been bought by customers from Medan.",
     "SELECT nama_barang FROM barang WHERE id_barang NOT IN (SELECT t.id_barang FROM transaksi AS t "
     "JOIN pelanggan AS p ON t.id_pelanggan = p.id_pelanggan WHERE p.kota = 'Medan')"),
]


def main():
    out = ROOT / "eval" / "indo_questions.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for i, (level, q, q_en, sql) in enumerate(Q, 1):
            f.write(json.dumps({"id": i, "level": level, "question": q, "question_en": q_en, "answer": sql},
                               ensure_ascii=False) + "\n")
    print(f"{len(Q)} soal tersimpan di {out}")


if __name__ == "__main__":
    main()
