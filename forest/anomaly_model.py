"""Feature engineering and production scoring shared by Colab and FastAPI."""

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ARTIFACT_SCHEMA = 2
PIPELINE_VERSION = "2.1.0"
BUSINESS_TIMEZONE = "Asia/Jakarta"
EXCLUDED_LOCS = frozenset({"Tempat Umum (Acara Umum)"})
MIN_HIST = 20
RARE_PERCENT = 5
MIN_FL_LOC = 5
MAX_FLAG_RATE = 0.12
SEED = 42
ORDER_COLUMNS = [
    "transaction_id", "tanggal_jual", "freelancer_id", "lokasi_penjualan", "total_botol",
]
NUM_FEATURES = ["log_total", "log_ratio_lokasi", "log_ratio_freelancer", "p_lokasi"]
NO_MODEL_SCORE = -np.inf


def _utc_timestamp(value):
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize(BUSINESS_TIMEZONE)
    return timestamp.tz_convert("UTC")


def read_sales(path):
    sales = pd.read_csv(path, encoding="utf-8-sig", dtype={col: "string" for col in ORDER_COLUMNS[:-1]})
    required = {*ORDER_COLUMNS, "is_anomaly", "anomaly_type"}
    missing = required.difference(sales.columns)
    if missing:
        raise ValueError(f"Missing CSV columns: {sorted(missing)}")
    for column in ("transaction_id", "freelancer_id", "lokasi_penjualan"):
        sales[column] = sales[column].str.strip()
        if sales[column].isna().any() or sales[column].eq("").any():
            raise ValueError(f"{column} must be present on every row")
    if sales["transaction_id"].duplicated().any():
        raise ValueError("transaction_id must be unique")
    if not sales["tanggal_jual"].str.contains(r"[Tt ]\d{2}:\d{2}", na=False).all():
        raise ValueError("tanggal_jual must contain a full date and time on every row")
    sales["tanggal_jual"] = pd.to_datetime(sales["tanggal_jual"].map(_utc_timestamp), utc=True)
    quantities = pd.to_numeric(sales["total_botol"], errors="coerce")
    if not (quantities.between(1, 2**53 - 1) & quantities.mod(1).eq(0)).all():
        raise ValueError("total_botol must be a positive integer")
    sales["total_botol"] = quantities.astype("int64")
    if not sales["is_anomaly"].isin([0, 1]).all():
        raise ValueError("is_anomaly must contain only 0 or 1")
    return sales.sort_values(["tanggal_jual", "transaction_id"], ignore_index=True)


def add_history(sales):
    """Compare each row with all same-freelancer orders at strictly earlier timestamps."""
    timestamp = "tanggal_jual"
    freelancer = "freelancer_id"
    location = "lokasi_penjualan"
    history = sales.sort_values(timestamp, kind="stable").copy()
    for group, output in (
        ([freelancer], "prior_orders"),
        ([freelancer, location], "prior_orders_at_location"),
    ):
        keys = [*group, timestamp]
        counts = history.groupby(keys).size().rename("orders_at_timestamp").reset_index()
        counts = counts.sort_values(timestamp, kind="stable")
        counts[output] = (
            counts.groupby(group)["orders_at_timestamp"].cumsum() - counts["orders_at_timestamp"]
        )
        history = history.merge(counts[[*keys, output]], on=keys, how="left", validate="many_to_one")

    median = pd.Series(np.nan, index=history.index)
    for _, group in history.groupby([freelancer, location], sort=False):
        first_at_timestamp = ~group[timestamp].duplicated()
        preceding_median = group["total_botol"].expanding().median().shift(1)
        median_by_timestamp = pd.Series(
            preceding_median.loc[first_at_timestamp].to_numpy(),
            index=group.loc[first_at_timestamp, timestamp],
        )
        median.loc[group.index] = group[timestamp].map(median_by_timestamp)
    history["prior_location_median"] = median.where(history["prior_orders_at_location"].ge(MIN_FL_LOC))
    return history


def assign_split(sales):
    """Keep transactions sharing a timestamp in one chronological partition."""
    timestamp = sales["tanggal_jual"]
    first_val = timestamp.iloc[int(len(sales) * 0.70)]
    first_test = timestamp.iloc[int(len(sales) * 0.85)]
    splits = np.select([timestamp.lt(first_val), timestamp.lt(first_test)], ["train", "val"], default="test")
    if set(splits) != {"train", "val", "test"}:
        raise ValueError("Need enough distinct timestamps for three chronological partitions")
    return sales.assign(split=splits)


def location_features(rows):
    total = rows["prior_orders"]
    count = rows["prior_orders_at_location"]
    eligible = total.ge(MIN_HIST) & ~rows["lokasi_penjualan"].isin(EXCLUDED_LOCS)
    # Integer comparison preserves the exact 5% boundary.
    low_share = (count * 100).lt(total * RARE_PERCENT)
    return pd.DataFrame({
        "p_lokasi": count / total.where(total.gt(0)),
        "location_signal_available": eligible,
        "loc_new": eligible & count.eq(0),
        "loc_rare": eligible & count.gt(0) & low_share,
    }, index=rows.index)


def fit_references(train):
    quantities = train.groupby("lokasi_penjualan")["total_botol"]
    q1, q3 = quantities.quantile(0.25), quantities.quantile(0.75)
    locations = location_features(train)
    p_neutral = locations.loc[locations["location_signal_available"], "p_lokasi"].median()
    return {
        "loc_med": quantities.median().to_dict(),
        "q3": q3.to_dict(),
        "iqr": (q3 - q1).replace(0, 1.0).to_dict(),
        "p_neutral": float(p_neutral) if pd.notna(p_neutral) else 0.0,
    }


def make_features(rows, references):
    location_median = rows["lokasi_penjualan"].map(references["loc_med"])
    historical_median = rows["prior_location_median"].astype(float).where(
        rows["prior_orders_at_location"].ge(MIN_FL_LOC)
    )
    freelancer_median = historical_median.fillna(location_median)
    location = location_features(rows)
    features = pd.DataFrame({
        "log_total": np.log1p(rows["total_botol"]),
        "log_ratio_lokasi": np.log(rows["total_botol"] / location_median),
        "log_ratio_freelancer": np.log(rows["total_botol"] / freelancer_median),
        "p_lokasi": location["p_lokasi"].where(location["location_signal_available"], references["p_neutral"]),
        "loc_new": location["loc_new"].astype(int),
        "loc_rare": location["loc_rare"].astype(int),
    }, index=rows.index)
    for name in references["loc_med"]:
        features["loc_" + name] = rows["lokasi_penjualan"].eq(name).astype(int)
    return features


def fit_pipeline(detector, features):
    scaler = ColumnTransformer(
        [("scale_numeric", StandardScaler(), NUM_FEATURES)],
        remainder="passthrough",
    )
    return make_pipeline(scaler, detector).fit(features)


def model_eligible(rows, references):
    location = rows["lokasi_penjualan"]
    return location.isin(references["loc_med"]) & ~location.isin(EXCLUDED_LOCS)


def model_scores(rows, references, pipeline):
    scores = pd.Series(NO_MODEL_SCORE, index=rows.index, dtype=float)
    eligible = model_eligible(rows, references)
    if eligible.any():
        scores.loc[eligible] = -pipeline.score_samples(make_features(rows.loc[eligible], references))
    return scores


def history_alerts(rows):
    location = location_features(rows)
    return location["loc_new"] | location["loc_rare"]


def score_order(artifact, order, history):
    rows = pd.DataFrame([{**order, **history}])
    location = location_features(rows).iloc[0]
    score = model_scores(rows, artifact["references"], artifact["pipeline"]).iat[0]
    references = artifact["references"]
    category = order["lokasi_penjualan"]
    threshold = artifact["threshold"]
    reasons = []
    if score >= threshold:
        reasons.append({
            "code": "ISOLATION_FOREST_ANOMALY",
            "message": "The combination of quantity and sales history is unusual for the fitted model.",
        })
    if location["loc_new"]:
        reasons.append({
            "code": "NEW_LOCATION_FOR_FREELANCER",
            "message": f"{category} did not appear in this freelancer's earlier orders.",
        })
    if location["loc_rare"]:
        reasons.append({
            "code": "RARE_LOCATION_FOR_FREELANCER",
            "message": (
                f"{category} appeared in {history['prior_orders_at_location']} of "
                f"{history['prior_orders']} earlier orders."
            ),
        })
    excluded = category in EXCLUDED_LOCS
    baseline_available = category in references["loc_med"]
    if excluded:
        status = "excluded_location"
    elif baseline_available:
        status = "scored"
    else:
        status = "no_training_reference"

    return {
        "transaction_id": order["transaction_id"],
        "is_anomaly": bool(reasons),
        "reasons": reasons,
        "model_version": artifact["model_version"],
        "scoring_status": status,
        "model_score": float(score) if np.isfinite(score) else None,
        "model_threshold": threshold,
        "location_median_cups": references["loc_med"].get(category),
        **history,
        "prior_location_share": float(location["p_lokasi"]) if pd.notna(location["p_lokasi"]) else None,
        "location_history_sufficient": history["prior_orders"] >= MIN_HIST,
    }


def load_artifact(path):
    artifact = joblib.load(Path(path))
    if artifact.get("artifact_schema") != ARTIFACT_SCHEMA:
        raise ValueError("Model artifact schema is incompatible. Use the artifact packaged with this API.")
    return artifact
