# Arloraka Coffee anomaly scoring API

This package contains the trained Isolation Forest pipeline and the FastAPI scorer. Isolation Forest scores each eligible order using quantity, location, and freelancer history. An order also receives a review alert if it satisfies the explicit new- or rare-location rule. The rule starts at 20 eligible past orders for a freelancer. A count of zero at the current location means new. A nonzero share strictly below 5% means rare.

The owner-review pilot uses a model cutoff of **0.5854** (stored as `0.5853791565956719`). The API loads this cutoff from the included model artifact and applies the location rule independently. The Colab also reports the stricter validation-tuned configuration for comparison. Revalidate the pilot cutoff if you retrain on a different dataset.

`Tempat Umum (Acara Umum)` is excluded from model and scaler fitting, location references, and all alerts on orders in that category. Public-event reports still count toward each freelancer's all-sales history. The exported pipeline was trained on synthetic data.

## Run the scoring service

Extract the entire ZIP into one directory. Use the Python major and minor version indicated in `requirements.txt`. Install the dependencies and start the private service.

```bash
python -m pip install -r requirements.txt
python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

`GET /health` reports the model version. `/docs` shows the request and response schema. `POST /score` uses the included `anomaly_model.joblib` by default. Deploy the bundled API and model together.

## Full-stack changes

1. Store the actual sale time in `tanggal_jual`, down to seconds or finer, using a timezone-aware database column such as PostgreSQL `TIMESTAMPTZ`. Send it as ISO 8601 with an offset, for example `2026-12-10T10:05:00+07:00`. If existing records have only a date, recover their actual times where possible. Keep unresolved date-only records out of this timestamp-based feature calculation.
2. When scoring a validated order, query the authoritative sales database for reports already saved at scoring time. Use the same `freelancer_id`, `tanggal_jual < current tanggal_jual`, and a different `transaction_id`. Count each report once. Reports must have valid input fields. Owner verification is a separate process, so pending reports qualify. Query a database view or table that can see recent commits. Use canonical location categories matching the order form and training CSV.
3. Build the three history fields below from that same query result. Send them with the new order to the scoring service. Compute aggregates on the server, using a single snapshot. The scoring service uses the trusted aggregates supplied by the backend.
4. Store `is_anomaly`, `reasons`, `scoring_status`, and `model_version` with the order. Show one owner-review notification per transaction ID when `is_anomaly` is true and display all reasons together. Update the dashboard reason mapping to handle `ISOLATION_FOREST_ANOMALY`, `NEW_LOCATION_FOR_FREELANCER`, and `RARE_LOCATION_FOR_FREELANCER`. Display `model_score` as a combined anomaly score if needed. It covers both quantity and history. Handle scoring failures separately from the owner's review decision.

### Example history query

The PostgreSQL example assumes `sales` contains one input-valid report per unique transaction ID. With a staging table, add its input-validity predicate. Bind parameters through the database driver. `$1` is freelancer ID, `$2` is the current full timestamp, `$3` is the current transaction ID, and `$4` is the current location.

```sql
WITH history AS (
    SELECT lokasi_penjualan, total_botol
    FROM sales
    WHERE freelancer_id = $1
      AND tanggal_jual < CAST($2 AS timestamptz)
      AND transaction_id <> $3
)
SELECT
    COUNT(*) AS prior_orders,
    COUNT(*) FILTER (WHERE lokasi_penjualan = $4) AS prior_orders_at_location,
    CASE
        WHEN COUNT(*) FILTER (WHERE lokasi_penjualan = $4) >= 5
        THEN percentile_cont(0.5) WITHIN GROUP (ORDER BY total_botol)
             FILTER (WHERE lokasi_penjualan = $4)
        ELSE NULL
    END AS prior_location_median
FROM history;
```

Send the counts as JSON integers. Send the median as a JSON number when there are at least five earlier orders in the same location, and as `null` otherwise. The model falls back to the fitted location median below five. Orders sharing the current timestamp are excluded. The current order can be scored before or after its insert because the query excludes its ID. Use the saved order timestamp on retries. Reuse a stored successful score to avoid duplicate review notifications.

### Example request

A freelancer has 20 earlier orders, including one in `Area Kampus`. A sale at another location is saved at 10:00. At 10:05, a new `Area Kampus` order sees 21 prior orders and one at the current location. The share is 1/21 or about 4.76%, which triggers a rare-location reminder. With 20 prior orders it would be exactly 5%.

```json
{
  "order": {
    "transaction_id": "ORD-0105",
    "tanggal_jual": "2026-12-10T10:05:00+07:00",
    "freelancer_id": "FL-01",
    "lokasi_penjualan": "Area Kampus",
    "total_botol": 8
  },
  "history": {
    "prior_orders": 21,
    "prior_orders_at_location": 1,
    "prior_location_median": null
  }
}
```

The response has `scoring_status: "excluded_location"` for public events. A location without a training reference receives `"no_training_reference"`. In that case the Isolation Forest score is null and the location-history rule can still flag the order. Handle the two statuses explicitly when presenting the result to the owner.
