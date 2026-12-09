# Margin-Pulse — Unit Economics & Margin Simulator

**Margin-Pulse** adalah aplikasi analitik *unit economics*, simulasi margin kontribusi, dan peramalan skenario bisnis berbasis **Python 3 Standard Library** dan **SQLite** (*zero external dependencies*).

Dirancang untuk membantu pengambilan keputusan penetapan harga (*pricing strategy*), evaluasi struktur biaya variabel (COGS), penentuan titik impas (*Break-Even Point*), serta pemetaan risiko profitabilitas per SKU.

---

## Fitur Utama

1. **Simulasi Skenario Multi-SKU (`--export-csv`)**
   Menghitung *Effective Price*, *Unit Variable Cost*, *Contribution Margin* (IDR & %), *Gross Profit*, *Net Operating Profit*, dan *Break-Even Point (BEP)* di berbagai skenario (`conservative`, `base`, `optimistic`).
2. **Target Profit & Margin Floor Solver (`--target-profit`)**
   Melakukan kalkulasi terbalik (*reverse unit economics*) untuk menentukan jumlah unit minimal yang harus terjual guna mencapai target laba bersih bulanan, batas harga jual minimal (*Break-Even Price Floor* & *Target Price Floor*), serta *Margin of Safety (MoS%)*.
3. **2D Price-vs-Cost Sensitivity Matrix (`--sensitivity`)**
   Menampilkan matriks sensitivitas dua dimensi yang memetakan dampak simultan fluktuasi harga jual (-10% s.d. +10%) dan perubahan biaya variabel (-5% s.d. +15%) terhadap laba bersih bulanan per SKU.
4. **Presisi Finansial & Penyimpanan Terstruktur**
   Menggunakan `decimal.Decimal` dengan pembulatan standar akuntansi (`ROUND_HALF_UP`) serta persistensi data relasional di SQLite yang otomatis di-seed dari berkas CSV.

---

## Struktur Direktori

    margin-pulse/
    ├── db/
    │   └── schema.sql              # Skema tabel relasional SQLite (products, cost_components, scenarios, results)
    ├── src/
    │   ├── __init__.py
    │   ├── db.py                   # Koneksi SQLite, inisialisasi skema, seeding CSV, dan persistensi hasil
    │   ├── engine.py               # Mesin kalkulasi unit economics, target solver, dan sensitivity matrix
    │   └── cli.py                  # Antarmuka baris perintah (CLI) dan eksportir laporan CSV
    ├── tests/
    │   ├── __init__.py
    │   └── test_engine.py          # Automated unit test suite berbasis unittest
    └── data/
        ├── samples/
        │   ├── products.csv        # Data master produk, harga jual, biaya tetap, dan target volume
        │   ├── cost_components.csv # Rincian komponen biaya variabel per SKU
        │   └── scenarios.csv       # Parameter delta harga, biaya, dan volume per skenario
        └── exports/                # Direktori output laporan simulasi & matriks dalam format CSV

---

## Panduan Menjalankan

Pastikan **Python 3.10+** sudah terpasang di sistem Anda (tidak memerlukan instalasi pustaka pihak ketiga).

### 1. Menjalankan Simulasi Skenario Standar

    python3 -m src.cli

Untuk mengekspor hasil simulasi ke `data/exports/simulation_results.csv`:

    python3 -m src.cli --export-csv

### 2. Analisis Target Laba & Price Floor

Menghitung volume penjualan minimal dan batas harga bawah untuk mencapai target laba bersih bulanan tertentu (contoh: Rp 5.000.000):

    python3 -m src.cli --target-profit 5000000

### 3. Matriks Sensitivitas Harga vs. Biaya Variabel (COGS)

Menampilkan matriks dampak perubahan harga dan biaya variabel untuk SKU tertentu (contoh: `SKU-001`):

    python3 -m src.cli --sensitivity SKU-001

Tambahkan flag `--export-csv` untuk menyimpan matriks ke `data/exports/sensitivity_sku-001.csv`:

    python3 -m src.cli --sensitivity SKU-001 --export-csv

### 4. Menjalankan Automated Unit Tests

    python3 -m unittest discover -s tests -v

---

## Contoh Output Analitik

    SKU      Skenario        CM/Unit     CM%      Laba/Bln    BEP
    --------------------------------------------------------------
    SKU-001  conservative      5,340  31.23%    -2,455,500    885
    SKU-001  base              7,500  41.67%      -750,000    600
    SKU-001  optimistic        8,925  47.22%     1,080,000    479
    SKU-002  conservative     15,640  50.39%     1,776,600    202
    SKU-002  base             18,000  56.25%     3,300,000    167
    SKU-002  optimistic       21,680  62.73%     6,485,000    139

---

## Arsitektur & Integrasi ERP

Tabel `products` dan `cost_components` menyertakan kolom metadata `source_ref`, `source_module`, dan `source_id` yang dirancang untuk mendukung integrasi lintas-modul dengan sistem *procurement* (seperti `procure-match`) maupun *cashflow ledger* (`finflow-ledger`), sehingga biaya variabel aktual dari *Purchase Order* atau *Vendor Invoice* dapat disinkronkan langsung ke dalam simulasi margin.

---

## Lisensi

Proyek ini dirilis untuk keperluan edukasi, riset rekayasa sistem informasi, dan portofolio pengembangan perangkat lunak bisnis.
