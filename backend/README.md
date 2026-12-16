# Backend - Arloraka Coffee (Monitoring Kontribusi Penjualan Freelancer)

REST API backend untuk mencatat, memverifikasi, dan memantau kontribusi penjualan freelancer Arloraka Coffee.

- **Tim Capstone:** A26-CS147
- **Stack:** FastAPI (Python) + PostgreSQL (Supabase) + SQLAlchemy 2.0 (Async) + Pydantic V2
- **Status Fitur:**
  - ✅ **Autentikasi & RBAC:** JWT Token untuk peran `management` dan `freelancer`.
  - ✅ **Master Produk:** CRUD produk kopi dengan pagination dan pencarian universal (`q`).
  - ✅ **Alur Laporan Penjualan:** Submit laporan, auto-hitung omzet & komisi 10% (pembulatan ke atas), upload bukti gambar/file.
  - ✅ **Alur Verifikasi:** Manajemen Approve, Reject, atau Minta Revisi (wajib alasan).
  - ✅ **Alur Revisi:** Freelancer kirim perbaikan dengan **ID laporan yang sama** (anti duplikasi).
  - ✅ **Universal Search & Pagination:** Pada semua endpoint inquiry laporan, produk, dan users.
  - ✅ **Seeder Database:** Script impor otomatis 6 master produk, 10 akun freelancer, dan 750 transaksi dummy (sinkron 0% selisih dengan acuan tim DS).

---

## 1. Prasyarat Sistem

- Python 3.12+ (direkomendasikan Python 3.12 - 3.14)
- Koneksi Internet (untuk koneksi ke PostgreSQL Cloud Supabase)

---

## 2. Langkah Setup & Instalasi Backend

Jalankan perintah berikut di terminal (PowerShell / Command Prompt / Terminal):

```bash
# 1. Masuk ke folder backend
cd backend

# 2. Buat virtual environment (jika belum ada)
python -m venv .venv

# 3. Aktifkan virtual environment
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# atau (Command Prompt CMD):
.\.venv\Scripts\activate.bat
# atau (Linux / macOS):
source .venv/bin/activate

# 4. Install seluruh dependensi
pip install -r requirements.txt -r requirements-dev.txt

# 5. Siapkan file konfigurasi environment
copy .env.example .env     # Windows
cp .env.example .env       # Linux/macOS
```

> **Catatan Database:** File `.env` sudah dikonfigurasikan terhubung ke database cloud PostgreSQL di **Supabase**. Pastikan nilai `DATABASE_URL` di file `.env` sudah terisi connection string Supabase.

---

## 3. Database Seeding (Mengisi 750 Data Dummy)

Untuk membuat tabel otomatis di database Supabase dan mengimpor master produk, akun freelancer, serta 750 data transaksi dummy:

```bash
python -m app.db.seed
```

---

## 4. Menjalankan Server Backend

Jalankan server menggunakan modul Uvicorn:

```bash
python -m uvicorn app.main:app --reload
```

Jika berhasil, server akan berjalan di:
- **Base URL:** `http://127.0.0.1:8000`
- **Health Check:** `http://127.0.0.1:8000/health`
- **Swagger Interactive API Docs:** `http://127.0.0.1:8000/docs`

---

## 5. Cara Pengujian API Melalui Browser (Swagger UI)

Pengujian API tidak memerlukan Postman, cukup menggunakan **Swagger UI** bawaan FastAPI yang interaktif di browser.

### A. Buka Halaman Pengujian
Buka browser dan akses URL:
👉 **`http://127.0.0.1:8000/docs`**

---

### B. Langkah Pengujian Langkah-demi-Langkah:

#### Langkah 1: Login untuk Mendapatkan Token JWT
1. Cari endpoint **`POST /api/v1/auth/login`**.
2. Klik tombol **Try it out** di sebelah kanan.
3. Masukkan akun uji coba pada kotak Request body:
   - **Login sebagai Manajemen (Admin):**
     ```json
     {
       "email": "admin@arloraka.com",
       "password": "admin123"
     }
     ```
   - **Login sebagai Freelancer (Contoh: Andi):**
     ```json
     {
       "email": "andi@freelance.arloraka.com",
       "password": "freelancer123"
     }
     ```
4. Klik tombol biru **Execute**.
5. Pada bagian **Server response (200 OK)**, copy nilai string `"access_token"` (tanpa tanda kutip).

---

#### Langkah 2: Memasang Token Autentikasi (Authorize)
1. Scroll ke bagian paling atas halaman Swagger UI.
2. Klik tombol hijau berikon gembok 🔒 **Authorize** di pojok kanan atas.
3. Di kolom isian **Value**, ketikkan format berikut:
   ```text
   Bearer <ACCESS_TOKEN_YANG_TADI_DICOPOY>
   ```
   *(Contoh: `Bearer eyJhbGciOi...`)*
4. Klik tombol **Authorize**, lalu klik **Close**.
5. Sekarang ikon gembok pada endpoint akan terkunci tertutup (menandakan kamu sudah login).

---

#### Langkah 3: Menguji Endpoint Fitur

1. **Cek Daftar Menu Kopi (`GET /api/v1/products`):**
   - Klik **Try it out** $\rightarrow$ **Execute**.
   - Output: 6 varian kopi resmi (Americano Rp 10.000, Aren Latte Rp 16.000, dll).
   - Fitur pencarian: Coba isi kolom `q` dengan kata `"aren"`, lalu Execute.

2. **Cek Laporan Transaksi (`GET /api/v1/reports`):**
   - Klik **Try it out** $\rightarrow$ **Execute**.
   - **Jika login sebagai Admin:** Menampilkan seluruh laporan transaksi (750 data) dengan pagination (`page`, `page_size`).
   - **Jika login sebagai Andi:** Backend secara otomatis hanya menampilkan laporan milik Andi (Role-Based Data Isolation).
   - Fitur pencarian: Coba isi kolom `q` dengan `"TRX-0010"` atau lokasi `"Car Free Day"`.

3. **Freelancer Mengirim Laporan Penjualan (`POST /api/v1/reports`):**
   - Hanya bisa dilakukan jika login sebagai Freelancer.
   - Masukkan ID produk dan kuantitas botol yang terjual. Omzet dan komisi 10% (dibulatkan ke atas) akan dihitung otomatis oleh server.

4. **Upload File Bukti Transaksi (`POST /api/v1/reports/{report_id}/proofs`):**
   - Masukkan `report_id` laporan yang ingin diunggah buktinya.
   - Pilih file foto nota/transfer (format JPG/PNG/PDF), lalu klik Execute.

5. **Manajemen Memverifikasi Laporan (`PATCH /api/v1/reports/{report_id}/verify`):**
   - Hanya bisa dilakukan jika login sebagai Admin.
   - Pilihan status: `approved`, `rejected`, atau `revision` (wajib mengisi `revision_notes`).

---

## 6. Daftar Kredensial Akun Uji Coba (Demo Accounts)

| Peran (Role) | Nama | Email | Password | Hak Akses |
| :--- | :--- | :--- | :--- | :--- |
| **Management** | Admin Arloraka | `admin@arloraka.com` | `admin123` | Akses penuh: kelola produk, verifikasi/revisi laporan, lihat semua data |
| **Freelancer** | Andi | `andi@freelance.arloraka.com` | `freelancer123` | Kirim laporan, upload bukti, revisi laporan sendiri |
| **Freelancer** | Bima | `bima@freelance.arloraka.com` | `freelancer123` | Akun freelancer mitra 2 |
| **Freelancer** | Citra | `citra@freelance.arloraka.com` | `freelancer123` | Akun freelancer mitra 3 |

*(Total ada 10 akun freelancer dummy: Andi, Bima, Citra, Dimas, Eka, Farhan, Gita, Hana, Iqbal, Jihan dengan password sama: `freelancer123`)*

---

## 7. Menjalankan Pengujian Otomatis (Pytest)

Untuk memvalidasi integritas fungsi hitung komisi, alur perbaikan revisi dengan ID yang sama, dan pembatasan peran antarpengguna:

```bash
python -m pytest -v
```
Seluruh 7 skenario pengujian bisnis lulus 100% tanpa error.

---

## 8. Integrasi AI (Anomaly Detection & Generative Summary)

Backend terhubung ke **dua layanan AI** sesuai arsitektur capstone.

### 8.1. AI Deteksi Laporan Janggal (Isolation Forest)

Model Isolation Forest dijalankan sebagai servis FastAPI terpisah, lalu dipanggil backend lewat HTTP. Tersedia dua paket yang kompatibel:

- `forest/` — khusus endpoint `POST /score`.
- `ai-service/` — versi terpadu: `POST /score` untuk anomali + `POST /summarize-dashboard` untuk ringkasan dashboard (Gemini). Backend saat ini tetap memakai `POST /score`, jadi bisa diarahkan ke salah satu paket tanpa perubahan kode.

**Alur:**

```
Freelancer POST /api/v1/reports
   → backend simpan laporan ke database
   → backend hitung riwayat freelancer (prior_orders, prior_orders_at_location, prior_location_median)
   → backend POST http://127.0.0.1:8001/score
   → hasil (is_anomaly, reasons, scoring_status, model_version, model_score) disimpan ke laporan
   → frontend menampilkan badge peringatan pada antrean verifikasi
```

**Menjalankan servis model AI:**

Model dilatih dengan `scikit-learn==1.6.1`, jadi **wajib memakai Python 3.13** (bukan 3.14).

```bash
# Sekali saja — buat venv khusus di folder forest dengan Python 3.13
py -3.13 -m venv forest/.venv
forest/.venv/Scripts/pip install -r forest/requirements.txt

# Jalankan servis AI (paket forest)
cd forest
.venv/Scripts/python.exe -m uvicorn api:app --host 127.0.0.1 --port 8001
```

Untuk memakai paket terpadu `ai-service/`, gunakan venv Python 3.13 yang sama (atau buat venv baru dari `ai-service/requirements.txt`):

```bash
forest/.venv/Scripts/python.exe -m uvicorn api:app --host 127.0.0.1 --port 8001 --app-dir ai-service
```

**Konfigurasi `.env`:**

```env
ANOMALY_SERVICE_URL=http://127.0.0.1:8001
ANOMALY_SERVICE_TIMEOUT=10.0
```

> Backend berjalan di port `8000`, sedangkan AI service memakai port `8001` agar tidak bentrok.

**Kolom hasil AI pada tabel `reports`:**

| Kolom | Tipe | Keterangan |
| :--- | :--- | :--- |
| `is_flagged_anomaly` | Boolean | `true` jika laporan ditandai anomali |
| `anomaly_reasons` | JSON | Daftar `{code, message}`, mis. `ISOLATION_FOREST_ANOMALY`, `NEW_LOCATION_FOR_FREELANCER`, `RARE_LOCATION_FOR_FREELANCER` |
| `scoring_status` | String | `scored`, `excluded_location`, `no_training_reference`, `no_location`, `error` |
| `model_version` | String | Versi model yang dipakai |
| `model_score` | Float | Skor anomali gabungan |
| `model_threshold` | Float | Ambang batas model (0.5854 pada pilot) |

**Sifat integrasi:** *best effort*. Jika servis AI mati atau timeout, laporan **tetap tersimpan** dengan `scoring_status = "error"` — tidak menggagalkan proses bisnis.

### 8.2. AI Generative Summary (Ringkasan Naratif Dashboard)

Endpoint baru untuk dashboard manajemen:

```
GET /api/v1/dashboard/summary?year=2026&month=12
```

Mengembalikan narasi ringkas performa penjualan + poin penting. Mendukung filter `year`, `month`, `start_date`, `end_date`.

**Dua mode kerja:**

| Mode | Kondisi | `source` |
| :--- | :--- | :--- |
| **LLM** | `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` terisi & API sehat | `llm` |
| **Template** | LLM belum dikonfigurasi **atau** API gagal/timeout | `template` |

**Konfigurasi `.env` (opsional — kosongkan untuk mode template):**

```env
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.provider.com/v1
LLM_MODEL=nama-model-generatif
LLM_TIMEOUT=20.0
```

> `LLM_BASE_URL` harus berakhir di `/v1` (atau base path yang sama); backend memanggil `{LLM_BASE_URL}/chat/completions`.

**Contoh respons:**

```json
{
  "period_label": "Desember 2026",
  "summary": "Pada Desember 2026, Arloraka Coffee mencatat 60 botol terjual dari 3 laporan yang disetujui, dengan total omzet Rp825.000. ...",
  "highlights": [
    "60 botol terjual dari 3 laporan disetujui, omzet Rp825.000.",
    "Komisi freelancer Rp82.500; pendapatan Arloraka Rp742.500.",
    "Produk terlaris: Kopi Susu Arloraka (35 botol, 63,6% omzet)."
  ],
  "source": "template",
  "model": null,
  "generated_at": "2026-12-11T12:46:59.865432Z"
}
```

**Sifat integrasi:** *always available*. Endpoint tidak pernah gagal karena API eksternal — selalu ada fallback deterministik yang akurat terhadap data.

### 8.3. Script Uji Integrasi AI

| Script | Fungsi |
| :--- | :--- |
| `tests/run_ai_test_real.bat` | Nyalakan model Isolation Forest **asli** → test deteksi anomali → matikan |
| `tests/run_ai_test.bat` | Versi mock (tanpa perlu Python 3.13) |
| `tests/run_ai_summary_test.bat` | Nyalakan mock LLM → test Generative Summary (LLM + fallback) |

```cmd
cd backend
tests\run_ai_test_real.bat
tests\run_ai_summary_test.bat
```
