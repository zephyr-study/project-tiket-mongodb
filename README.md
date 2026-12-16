# Sistem Pengelolaan Layanan dan Tiket Bantuan Berbasis Document Database (MongoDB)

Prototipe sistem pengelolaan tiket layanan bantuan berbasis **MongoDB 7.0** menggunakan dataset publik *Customer IT Support — Multilingual Customer Support Tickets* (versi 10) tanpa rekayasa data sintetis. Proyek ini berfokus pada audit kualitas data, penyamaran informasi pribadi (PII), pemodelan dokumen JSON (*embedded* vs *referenced*), validasi skema `$jsonSchema`, strategi indeks, analisis 4 kueri agregasi, serta pengujian performa kueri.

---

## 1. Sumber Dataset, Atribusi, & Lisensi

* **Judul Dataset:** Customer IT Support — Multilingual Customer Support Tickets
* **Pembuat (Author):** Tobias Bueck (`tobiasbueck`)
* **Tautan Utama (Kaggle):** https://www.kaggle.com/datasets/tobiasbueck/multilingual-customer-support-tickets
* **Versi yang Dirujuk:** Versi 10 — https://www.kaggle.com/datasets/tobiasbueck/multilingual-customer-support-tickets/versions/10
* **Alternatif Mirror (Hugging Face):** https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets
* **Tanggal Akses:** 15 Desember 2026
* **Lisensi:**
  * Halaman Kaggle versi 10 mencantumkan lisensi **CC BY 4.0** (*Attribution 4.0 International*).
  * **Perhatian:** Mirror pada Hugging Face mencantumkan **CC BY-NC 4.0** (*Non-Commercial*). Kedua sumber **tidak** diasumsikan memiliki lisensi yang identik; proyek ini mengacu secara langsung pada distribusi Kaggle versi 10 dengan atribusi penuh kepada pembuat asli.

### Langkah Pengunduhan Dataset

1. Buka halaman versi 10 dataset di Kaggle melalui tautan di atas dan unduh arsip ZIP (`archive.zip`).
2. Ekstrak seluruh berkas CSV ke dalam direktori `data/raw/`:
   ```bash
   unzip /path/ke/archive.zip -d data/raw/
   ```
3. **Kebijakan Privasi (PII):** Direktori `data/raw/` secara sengaja dimasukkan ke `.gitignore` dan **tidak diunggah** ke repositori ini untuk mencegah kebocoran informasi pribadi mentah. Hanya 5 contoh dokumen JSON yang telah melalui penyamaran PII (`data/samples/sample_5_docs.json`) yang disertakan.

---

## 2. Temuan Audit & Pemilihan File Sumber

Arsip Kaggle versi 10 memuat 5 berkas CSV. Berdasarkan hasil audit (`src/01_audit_dataset.py` -> `outputs/audit/audit_report.json`), berkas **`aa_dataset-tickets-multi-lang-5-2-50-version.csv`** dipilih sebagai sumber tunggal utama dengan alasan teknis:

| Nama Berkas CSV | Baris | Kolom | Bahasa | Alasan Pemilihan / Penolakan |
| :--- | :---: | :---: | :---: | :--- |
| **`aa_dataset-tickets-multi-lang-5-2-50-version.csv`** | **28.587** | **16** | `en`, `de` | **Dipilih.** Sesuai referensi versi 10 (28.587 baris), 0 duplikat eksak, skema lengkap (`subject`, `body`, `answer`, `type`, `queue`, `priority`, `language`, `version`, `tag_1..8`), encoding UTF-8 valid. |
| `dataset-tickets-multi-lang-4-20k.csv` | 20.000 | 15 | `en`, `de` | Ditolak untuk digabung karena memiliki **8.308 tiket tumpang tindih (41,54%)** dengan file 28k. |
| `dataset-tickets-german_normalized_50_5_2.csv` | 13.178 | 5 | `de` | Ditolak: tidak memiliki `answer`, `type`, dan `tag_*`, serta memuat domain non-IT (Pets, News, Health). |
| `dataset-tickets-multi-lang3-4k.csv` | 4.000 | 17 | 5 bahasa | Ditolak: versi lebih lama dengan kolom `tag_9` 100% kosong. |
| `dataset-tickets-german_normalized.csv` | 2.125 | 5 | `de` | Ditolak: hanya 5 kolom tanpa jawaban agen maupun tag. |

**Ringkasan Kualitas Data & Privasi pada File Terpilih (28.587 baris):**

* **Nilai Kosong:** `subject` kosong pada **3.838 baris (13,43%)** dan `answer` kosong pada **7 baris (0,02%)**; dipertahankan eksplisit sebagai `null`. Kolom `tag_2` s.d. `tag_8` bersifat *sparse* (hingga **98,02% kosong** pada `tag_8`), sehingga digabungkan ke *array* `tags` tanpa nilai `null`.
* **Privasi (PII):** Ditemukan **83 kemunculan pola nomor telepon pada 81 baris** (1 di `body`, 81 baris / 82 kemunculan di `answer`; 0 email & 0 IPv4). Seluruhnya disamarkan menjadi `[REDACTED_PHONE]` sebelum disimpan ke MongoDB.
* **Batasan Dataset:** Dataset tidak memiliki kolom alur status (`open -> closed`), *timestamp* penyelesaian, identitas pelanggan, atau utas komentar berulang, sehingga fitur-fitur tersebut tidak direkayasa.

---

## 3. Tech Stack & Struktur Direktori

* **Database:** MongoDB 7.0 (Docker Compose)
* **Driver & ETL:** Python 3.11, `pymongo`, `pandas`, `chardet`, `python-dotenv`
* **Antarmuka Prototipe:** Streamlit (filter `Bahasa`, `Prioritas`, `Tipe Tiket`, `Antrean (Queue)`, `Status Subject`, `Tag`, & `Kata Kunci Text Index`, CRUD tervalidasi `$jsonSchema`, 4 agregasi, serta ekspor CSV/JSON)

```text
project-akhir-tiket-mongodb/
├── docker-compose.yml              # Container MongoDB 7.0 + volume persisten
├── .env.example                    # Template variabel lingkungan
├── requirements.txt                # Dependensi Python
├── app.py                          # Aplikasi prototipe minimum (Streamlit)
├── data/
│   ├── raw/                        # [GITIGNORED] 5 berkas CSV mentah hasil ekstrak
│   └── samples/sample_5_docs.json  # 5 contoh dokumen asli (PII sudah disamarkan)
├── src/
│   ├── config.py                   # Koneksi MongoDB & konfigurasi path
│   ├── schema.py                   # Validasi $jsonSchema & definisi 4 indeks
│   ├── queries.py                  # Fungsi CRUD, filter kombinasi, & 4 agregasi
│   ├── 01_audit_dataset.py         # Audit 5 CSV (overlap, null, encoding, PII)
│   ├── 02_etl_mongodb.py           # Masking PII, transformasi JSON, & bulk insert
│   └── 03_benchmark_mongodb.py     # Benchmark indeks, embedded vs ref, & uji validasi
├── outputs/
│   ├── audit/audit_report.json     # Hasil audit 5 file CSV
│   ├── logs/                       # [GITIGNORED] Statistik impor (import_summary.json)
│   └── benchmarks/                 # Hasil pengukuran kueri (.json & .csv)
├── scripts/demo/                   # Skrip otomatisasi demo VHS & Playwright
└── docs/
    ├── diagram_dokumen.md          # Diagram model dokumen & rancangan layar
    └── assets/                     # Animasi demo pipeline, mongosh, & Streamlit
```

---

## 4. Cara Instalasi & Urutan Menjalankan Proyek

```bash
# 1. Instal dependensi Python
pip install -r requirements.txt

# 2. Siapkan konfigurasi lingkungan
cp .env.example .env

# 3. Jalankan container MongoDB 7.0
docker compose up -d

# 4. Jalankan audit dataset mentah (membutuhkan file CSV di data/raw/)
python src/01_audit_dataset.py

# 5. Jalankan ETL (Masking PII, Validasi $jsonSchema, Indeks, & Impor 28.587 dokumen)
python src/02_etl_mongodb.py

# 6. Jalankan benchmark performa kueri, pengujian validasi, & 4 kueri agregasi
python src/03_benchmark_mongodb.py

# 7. Jalankan aplikasi prototipe Streamlit
streamlit run app.py
```

---

## 5. Demo Pipeline, Verifikasi MongoDB, & Aplikasi

### 1. Urutan Running Pipeline (Docker, Audit, ETL, & Benchmark)

![Urutan Running Pipeline](docs/assets/01_pipeline_run.gif)

### 2. Verifikasi Dokumen, Indeks, & PII Masking di MongoDB (`mongosh`)

![Verifikasi MongoDB](docs/assets/02_mongodb_verify.gif)

### 3. Demo Aplikasi Streamlit (Filter Kombinasi + Antrean, Validasi `$jsonSchema`, CRUD, & 4 Agregasi)

![Demo Streamlit](docs/assets/03_streamlit_demo.gif)

---

## 6. Ringkasan Hasil Impor, Benchmark, & Agregasi

### Statistik Impor ETL (`src/02_etl_mongodb.py`)

* **Baris Sumber:** 28.587 | **Berhasil Diimpor:** 28.587 | **Duplikat:** 0 | **Gagal:** 0
* **Baris Disamarkan PII:** 81 baris (83 penggantian `[REDACTED_PHONE]`) | **Durasi:** 8,65 detik

### Benchmark Performa Indeks (`COLLSCAN` vs `FETCH -> IXSCAN`)

| Kueri Uji | Hasil (`nReturned`) | Tanpa Indeks (`COLLSCAN`) | Dengan Indeks (`IXSCAN`) |
| :--- | :---: | :---: | :---: |
| **Q1** Filter Kombinasi Klasifikasi (`en`, `high`, `Incident`) | 2.812 | 20 ms (28.587 docs) | **7 ms** (2.812 docs) |
| **Q2** Filter Multikey Tag (`tags: "Security"`) | 7.038 | 18 ms (28.587 docs) | **7 ms** (7.038 docs) |
| **Q3** Kombinasi Klasifikasi + Tag (`de`, `high`, `Technical`) | 1 | 15 ms (28.587 docs) | **0 ms** (2 docs) |
| **Q4** Filter `language: "en"` + `subject: null` | 2.607 | **15 ms** (28.587 docs) | 21 ms (16.338 docs)* |

*\*Catatan Q4: Karena `subject` tidak termasuk dalam compound index dan nilai `en` mencakup 57% koleksi, pemindaian indeks + random fetch menjadi sedikit lebih lambat dibanding sequential `COLLSCAN`.*

### Benchmark Desain Dokumen (*Embedded* vs *Referenced*)

Mengambil 500 tiket bertag `Security` beserta seluruh daftar tag-nya:

* **Embedded Array (`tags`):** **3,97 ms**
* **Referenced Collection (`$lookup`):** **26,49 ms** *(desain embedded ~6,67x lebih cepat)*

### Pengujian Validasi & 4 Kueri Agregasi

* **Validasi `$jsonSchema`:** Uji *body* kosong (`Test_Body_Kosong`) dan nilai prioritas ilegal (`Test_Priority_Tidak_Valid`) keduanya ditolak langsung oleh MongoDB dengan **error code 121**.
* **Sorotan 4 Agregasi:**
  1. **Tipe & Prioritas:** `Incident` prioritas `high` tertinggi (4.931 tiket), diikuti `Incident` `medium` (4.373 tiket).
  2. **Bahasa & Antrean:** `Technical Support` paling padat di `en` (4.737) dan `de` (3.625).
  3. **Top 3 Tags (`$unwind`):** `Tech Support` (16.505), `IT` (16.325), dan `Performance` (13.374).
  4. **Kelengkapan Data:** Tiket `en` memiliki rasio `subject` kosong lebih tinggi (**15,96%**) dibanding `de` (**10,05%**), dengan rata-rata tag seragam (~4,70 tag/tiket).

Lihat detail diagram model dokumen dan rancangan antarmuka pada [`docs/diagram_dokumen.md`](docs/diagram_dokumen.md).