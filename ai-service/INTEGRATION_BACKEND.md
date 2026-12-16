# Panduan Integrasi Backend PostgreSQL ke `ai-service`

Dokumen ini berisi kontrak integrasi dan query PostgreSQL siap pakai agar layanan backend dapat memanggil `POST /score` dan `POST /summarize-dashboard` sesuai skema `arloraka.sales_reports` pada `database/schema.sql`.

---

## 1. Migrasi Kolom Hasil Deteksi Anomali (`database/schema.sql`)

Tabel `arloraka.sales_reports` belum memiliki kolom penampung hasil penilaian `/score`. Tambahkan migrasi berikut (dan jalankan `npm --prefix database test` setelah perubahan skema):

```sql
ALTER TABLE arloraka.sales_reports
    ADD COLUMN IF NOT EXISTS is_anomaly BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS anomaly_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS scoring_status TEXT,
    ADD COLUMN IF NOT EXISTS model_score DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS model_version TEXT;
```

---

## 2. Integrasi `POST /score` (Deteksi Anomali Transaksi)

### Aturan Wajib Payload
1. `tanggal_jual` wajib berformat ISO-8601 lengkap dengan jam dan offset zona waktu (`+07:00`). Karena kolom `sale_date` bertipe `DATE`, gabungkan dengan komponen jam `created_at` pada zona `Asia/Jakarta`.
2. Riwayat `prior_orders` dan `prior_orders_at_location` hanya menghitung transaksi milik `freelancer_id` yang sama pada waktu **sebelumnya** (`<`, bukan `<=`).
3. `prior_location_median` wajib bernilai `null` apabila `prior_orders_at_location < 5`.

### Query PostgreSQL (`$1 = report_id`)
```sql
WITH target AS (
    SELECT
        report_id,
        freelancer_id,
        sale_date,
        sale_location,
        total_bottles,
        created_at
    FROM arloraka.sales_reports
    WHERE report_id = $1
),
prior AS (
    SELECT
        r.sale_location,
        r.total_bottles
    FROM arloraka.sales_reports r
    CROSS JOIN target t
    WHERE r.freelancer_id = t.freelancer_id
      AND r.status <> 'rejected'
      AND (
          r.sale_date < t.sale_date
          OR (r.sale_date = t.sale_date AND r.created_at < t.created_at)
      )
)
SELECT
    t.report_id AS transaction_id,
    to_char(t.sale_date, 'YYYY-MM-DD')
        || 'T'
        || to_char(t.created_at AT TIME ZONE 'Asia/Jakarta', 'HH24:MI:SS')
        || '+07:00' AS tanggal_jual,
    t.freelancer_id,
    t.sale_location AS lokasi_penjualan,
    t.total_bottles AS total_botol,
    (SELECT COUNT(*)::int FROM prior) AS prior_orders,
    (SELECT COUNT(*)::int FROM prior WHERE sale_location = t.sale_location) AS prior_orders_at_location,
    CASE
        WHEN (SELECT COUNT(*) FROM prior WHERE sale_location = t.sale_location) >= 5 THEN
            (
                SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_bottles)::float8
                FROM prior
                WHERE sale_location = t.sale_location
            )
        ELSE NULL
    END AS prior_location_median
FROM target t;
```

---

## 3. Integrasi `POST /summarize-dashboard` (Mode `agregat` — Direkomendasikan)

Mengirim hasil agregasi langsung dari PostgreSQL mencegah baris transaksi mentah keluar dari database dan menjaga latensi tetap rendah.

### Parameter Query
* `$1`: `prev_start` (`DATE`, Senin awal pekan pembanding / tanggal 1 bulan pembanding, inklusif)
* `$2`: `report_start` (`DATE`, Senin awal pekan laporan / tanggal 1 bulan laporan, inklusif)
* `$3`: `current_start` (`DATE`, Senin awal pekan berjalan / tanggal 1 bulan berjalan, eksklusif)
* `$4`: `freelancer_id` (`TEXT`, isi `NULL` untuk peran `'manajemen'`)
* `$5`: `is_dummy` (`BOOLEAN`, `FALSE` untuk data operasional atau `TRUE` untuk data simulasi)

### Query PostgreSQL
```sql
WITH scoped AS (
    SELECT
        sale_date,
        status,
        is_anomaly,
        total_bottles,
        gross_amount,
        commission_amount,
        CASE
            WHEN sale_location IN (
                'Car Free Day', 'Acara Organisasi', 'Event Komunitas',
                'Tempat Umum (Acara Umum)', 'Acara Umum'
            ) THEN 'Acara Umum'
            ELSE 'Reguler'
        END AS location_group
    FROM arloraka.sales_reports
    WHERE is_dummy = $5
      AND sale_date >= $1
      AND sale_date < $3
      AND ($4::text IS NULL OR freelancer_id = $4::text)
),
totals AS (
    SELECT
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date >= $2)::int AS rep_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2), 0)::bigint AS rep_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date >= $2), 0)::int AS rep_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2), 0)::bigint AS rep_komisi,
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date < $2)::int AS prev_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date < $2), 0)::bigint AS prev_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date < $2), 0)::int AS prev_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date < $2), 0)::bigint AS prev_komisi,
        COUNT(*) FILTER (WHERE status = 'pending' AND sale_date >= $2)::int AS pending_count,
        COUNT(*) FILTER (WHERE status = 'revision' AND sale_date >= $2)::int AS revision_count,
        COUNT(*) FILTER (WHERE status = 'pending' AND is_anomaly = TRUE AND sale_date >= $2)::int AS flagged_pending_count,
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Reguler')::int AS reg_rep_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Reguler'), 0)::bigint AS reg_rep_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Reguler'), 0)::int AS reg_rep_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Reguler'), 0)::bigint AS reg_rep_komisi,
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Reguler')::int AS reg_prev_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Reguler'), 0)::bigint AS reg_prev_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Reguler'), 0)::int AS reg_prev_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Reguler'), 0)::bigint AS reg_prev_komisi,
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Acara Umum')::int AS evt_rep_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Acara Umum'), 0)::bigint AS evt_rep_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Acara Umum'), 0)::int AS evt_rep_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date >= $2 AND location_group = 'Acara Umum'), 0)::bigint AS evt_rep_komisi,
        COUNT(*) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Acara Umum')::int AS evt_prev_count,
        COALESCE(SUM(gross_amount) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Acara Umum'), 0)::bigint AS evt_prev_omzet,
        COALESCE(SUM(total_bottles) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Acara Umum'), 0)::int AS evt_prev_botol,
        COALESCE(SUM(commission_amount) FILTER (WHERE status = 'approved' AND sale_date < $2 AND location_group = 'Acara Umum'), 0)::bigint AS evt_prev_komisi
    FROM scoped
)
SELECT
    *,
    CASE
        WHEN prev_omzet = 0 THEN NULL
        ELSE ROUND(((rep_omzet - prev_omzet)::numeric * 100) / prev_omzet, 1)::float8
    END AS perubahan_omzet_persen,
    (rep_botol - prev_botol)::int AS perubahan_botol
FROM totals;
```