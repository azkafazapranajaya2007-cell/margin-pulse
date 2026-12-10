# Margin-Pulse — Autonomous Unit Economics & Margin Simulator (v2.0)

[![Architecture diagram](https://gitdiagram.com/diagram-badge.svg)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=badge)

**Margin-Pulse** adalah aplikasi analitik *unit economics*, simulasi risiko stokastik, dan mesin optimasi portofolio produksi otonom berbasis **Python 3 Standard Library** dan **SQLite** (*zero external dependencies*).

Dirancang untuk membantu pengambilan keputusan penetapan harga (*pricing strategy*), evaluasi struktur biaya variabel (COGS), penentuan titik impas (*Break-Even Point*), pemetaan risiko finansial berbasis **Monte Carlo Profit-at-Risk (PaR)**, serta alokasi modal kerja lintas SKU di bawah pagar pembatas **Bounded Autonomy**.

---

## Arsitektur Sistem

[![Architecture diagram of azkafazapranajaya2007-cell/margin-pulse](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse/diagram.png)](https://gitdiagram.com/azkafazapranajaya2007-cell/margin-pulse?utm_source=readme&utm_medium=picture)

---

## Fitur Utama

1. **Simulasi Skenario Multi-SKU (`--export-csv`)**
   Menghitung *Effective Price*, *Unit Variable Cost*, *Contribution Margin* (IDR & %), *Gross Profit*, *Net Operating Profit*, dan *Break-Even Point (BEP)* di berbagai skenario (`conservative`, `base`, `optimistic`).
2. **Target Profit & Margin Floor Solver (`--target-profit`)**
   Melakukan kalkulasi terbalik (*reverse unit economics*) untuk menentukan jumlah unit minimal yang harus terjual guna mencapai target laba bersih bulanan, batas harga jual minimal (*Break-Even Price Floor* & *Target Price Floor*), serta *Margin of Safety (MoS%)*.
3. **2D Price-vs-Cost Sensitivity Matrix (`--sensitivity`)**
   Menampilkan matriks sensitivitas dua dimensi yang memetakan dampak simultan fluktuasi harga jual (-10% s.d. +10%) dan perubahan biaya variabel (-5% s.d. +15%) terhadap laba bersih bulanan per SKU.
4. **Autonomous Monte Carlo Profit-at-Risk & Bounded Autonomy (`--autopilot`)**
   Menjalankan 10.000 simulasi stokastik terhadap volatilitas harga jual, biaya bahan baku, dan volume permintaan untuk menghitung *Mean/Median Profit*, *Value-at-Risk (VaR 95%)*, dan probabilitas rugi—sekaligus menetapkan zona keputusan otonom:
   * `GREEN [AUTO_EXECUTE]`: Margin stabil, kapasitas produksi penuh & promo normal diizinkan.
   * `YELLOW [AUTO_GUARDRAIL]`: Risiko moderat, blokir diskon berlebih & kunci *price floor* aman.
   * `RED [APPROVAL_GATE]`: Risiko kritis, tahan ekspansi stok & ajukan persetujuan *re-pricing*.
5. **Multi-Constraint Portfolio Optimizer (`--optimize-budget`)**
   Mengoptimalkan alokasi unit produksi lintas SKU di bawah batas anggaran modal kerja berdasarkan rasio *Return on Working Capital*, sekaligus mematuhi pagar *Bounded Autonomy* dengan memblokir alokasi modal untuk SKU berstatus `RED`.
6. **Presisi Finansial & Penyimpanan Terstruktur**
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
    │   ├── autonomous.py           # Monte Carlo PaR simulator, Bounded Autonomy policy engine, & portfolio optimizer
    │   └── cli.py                  # Antarmuka baris perintah (CLI) dan eksportir laporan CSV
    ├── tests/
    │   ├── __init__.py
    │   ├── test_engine.py          # Automated unit test suite untuk deterministic engine
    │   └── test_autonomous.py      # Automated unit test suite untuk Monte Carlo PaR & portfolio optimizer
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

    python -m src.cli

Untuk mengekspor hasil simulasi ke `data/exports/simulation_results.csv`:

    python -m src.cli --export-csv

### 2. Analisis Target Laba & Price Floor

Menghitung volume penjualan minimal dan batas harga bawah untuk mencapai target laba bersih bulanan tertentu (contoh: Rp 5.000.000):

    python -m src.cli --target-profit 5000000

### 3. Matriks Sensitivitas Harga vs. Biaya Variabel (COGS)

Menampilkan matriks dampak perubahan harga dan biaya variabel untuk SKU tertentu (contoh: `SKU-001`):

    python -m src.cli --sensitivity SKU-001

Tambahkan flag `--export-csv` untuk menyimpan matriks ke `data/exports/sensitivity_sku-001.csv`:

    python -m src.cli --sensitivity SKU-001 --export-csv

### 4. Autonomous Monte Carlo Profit-at-Risk (`--autopilot`)

Menjalankan 10.000 simulasi risiko stokastik dan evaluasi *Bounded Autonomy* pada seluruh portofolio SKU (atau filter dengan `--sku SKU-001`):

    python -m src.cli --autopilot --cost-vol 0.08 --iterations 10000

### 5. Multi-Constraint Portfolio Optimizer (`--optimize-budget`)

Menentukan alokasi produksi optimal di bawah batas anggaran modal kerja tertentu (contoh: Rp 5.000.000):

    python -m src.cli --optimize-budget 5000000

### 6. Menjalankan Automated Unit Tests

    python -m unittest discover -s tests -v

---

## Contoh Output Analitik

### Output Simulasi Deterministik

    SKU      Skenario        CM/Unit     CM%      Laba/Bln    BEP
    --------------------------------------------------------------
    SKU-001  conservative      5,340  31.23%    -2,455,500    885
    SKU-001  base              7,500  41.67%      -750,000    600
    SKU-001  optimistic        8,925  47.22%     1,080,000    479
    SKU-002  conservative     15,640  50.39%     1,776,600    202
    SKU-002  base             18,000  56.25%     3,300,000    167
    SKU-002  optimistic       21,680  62.73%     6,485,000    139

### Output Autonomous Portfolio Optimizer (`--optimize-budget 5000000`)

    AUTONOMOUS PORTFOLIO OPTIMIZER | Anggaran Modal Kerja: Rp 5,000,000
    ================================================================================================
    [SKU-001] Kopi Susu Gula Aren 250ml
      Alokasi Produksi : 0 / 500 unit
      Modal Terpakai   : Rp            0 | Laba Bersih Proyeksi : Rp   -4,500,000
      Keputusan Mesin  : DITAHAN (Zona RED / Margin Negatif - Cegah Pembakaran Kas)
    ------------------------------------------------------------------------------------------------
    [SKU-002] Tepung Kulit Kentang Gluten-Free 500g
      Alokasi Produksi : 350 / 350 unit
      Modal Terpakai   : Rp    4,900,000 | Laba Bersih Proyeksi : Rp    3,300,000
      Keputusan Mesin  : OPTIMAL PENUH (350/350 unit | ROI Modal 128.6%)
    ------------------------------------------------------------------------------------------------
    Total Modal Terpakai : Rp 4,900,000 (Sisa Kas: Rp 100,000)
    Total Laba Portofolio: Rp -1,200,000 / bulan

---

## Arsitektur & Integrasi ERP

Tabel `products` dan `cost_components` menyertakan kolom metadata `source_ref`, `source_module`, dan `source_id` yang dirancang untuk mendukung integrasi lintas-modul dengan sistem *procurement* (seperti `procure-match`) maupun *cashflow ledger* (`finflow-ledger`), sehingga biaya variabel aktual dari *Purchase Order* atau *Vendor Invoice* dapat disinkronkan langsung ke dalam simulasi margin dan evaluasi risiko otonom.

---

## Lisensi

Proyek ini dirilis untuk keperluan edukasi, riset rekayasa sistem informasi, dan portofolio pengembangan perangkat lunak bisnis.
