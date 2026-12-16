"""End-to-end test: backend <-> AI anomaly scoring integration.

Menggunakan ASGITransport (in-memory SQLite) untuk backend, dan memanggil
scoring service sungguhan yang berjalan di ``ANOMALY_SERVICE_URL`` (mock atau
forest asli). Skrip ini:
  1. Registrasi akun management + freelancer
  2. Login keduanya
  3. Buat produk
  4. Buat 20+ laporan untuk memenuhi ambang riwayat (>=20 prior orders)
  5. Buat laporan "anomali" di lokasi baru -> harus terdeteksi NEW_LOCATION
  6. Buat laporan dengan jumlah botol ekstrem -> harus terdeteksi ISOLATION_FOREST
  7. Cetak field-field anomaly dari setiap response
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app

# --- DB test (in-memory SQLite) ---
test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False}
)
TestSessionLocal = async_sessionmaker(
    bind=test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)


def section(title: str):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def dump(label: str, data: dict):
    print(f"\n--- {label} ---")
    print(json.dumps(data, indent=2, default=str, ensure_ascii=False))


async def main():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        section("0. Cek AI scoring service hidup")
        import httpx as _httpx
        scoring_url = settings.anomaly_service_url.rstrip("/")
        try:
            h = _httpx.get(f"{scoring_url}/health", timeout=5)
            print(f"GET {scoring_url}/health -> {h.status_code}")
            print(json.dumps(h.json(), indent=2))
        except Exception as e:
            print(f"!! Scoring service tidak terjangkau: {e}")
            print(f"   Jalankan service di {scoring_url}")
            return

        section("1. Registrasi akun")
        mgmt = await ac.post("/api/v1/auth/register", json={
            "name": "Manajer Arloraka", "email": "mgmt@arloraka.co.id",
            "password": "Password123", "role": "management",
        })
        fl = await ac.post("/api/v1/auth/register", json={
            "name": "Freelancer Satu", "email": "fl1@arloraka.co.id",
            "freelancer_code": "FL-01", "password": "Password123",
            "role": "freelancer",
        })
        dump("register management", mgmt.json())
        dump("register freelancer", fl.json())

        section("2. Login")
        mgmt_login = await ac.post("/api/v1/auth/login", json={
            "email": "mgmt@arloraka.co.id", "password": "Password123"})
        fl_login = await ac.post("/api/v1/auth/login", json={
            "email": "fl1@arloraka.co.id", "password": "Password123"})
        mgmt_token = mgmt_login.json()["access_token"]
        fl_token = fl_login.json()["access_token"]
        print(f"management token: {mgmt_token[:20]}...")
        print(f"freelancer token: {fl_token[:20]}...")

        section("3. Buat produk (management)")
        prod = await ac.post("/api/v1/products", json={
            "product_code": "PRD-001", "name": "Kopi Susu Arloraka",
            "price": 15000, "is_active": True,
        }, headers={"Authorization": f"Bearer {mgmt_token}"})
        dump("create product", prod.json())
        product_id = prod.json()["id"]

        section("4. Seed 22 laporan normal (memenuhi ambang riwayat >=20)")
        base_time = datetime.now(UTC) - timedelta(days=30)
        for i in range(22):
            t = base_time + timedelta(minutes=5 * i)
            r = await ac.post("/api/v1/reports", json={
                "report_date": t.isoformat(),
                "payment_method": "Cash",
                "sale_location": "Area Kampus",
                "notes": f"laporan normal #{i+1}",
                "items": [{"product_id": product_id, "quantity": 6}],
            }, headers={"Authorization": f"Bearer {fl_token}"})
            if r.status_code != 201:
                print(f"!! report #{i+1} gagal: {r.status_code} {r.text}")
                return
        # tampilkan laporan terakhir sebagai sampel field anomaly
        last_normal = r.json()
        dump("sample laporan normal (field anomaly)", {
            "id": last_normal["id"],
            "is_flagged_anomaly": last_normal["is_flagged_anomaly"],
            "anomaly_reasons": last_normal["anomaly_reasons"],
            "scoring_status": last_normal["scoring_status"],
            "model_version": last_normal["model_version"],
            "model_score": last_normal["model_score"],
            "model_threshold": last_normal["model_threshold"],
        })

        section("5. Laporan di LOKASI BARU (harus NEW_LOCATION_FOR_FREELANCER)")
        t_new = datetime.now(UTC) + timedelta(minutes=1)
        r_new = await ac.post("/api/v1/reports", json={
            "report_date": t_new.isoformat(),
            "payment_method": "QRIS",
            "sale_location": "Car Free Day",
            "notes": "coba lokasi baru",
            "items": [{"product_id": product_id, "quantity": 4}],
        }, headers={"Authorization": f"Bearer {fl_token}"})
        new = r_new.json()
        dump("laporan lokasi baru", {
            "id": new["id"], "sale_location": new["sale_location"],
            "is_flagged_anomaly": new["is_flagged_anomaly"],
            "anomaly_reasons": new["anomaly_reasons"],
            "scoring_status": new["scoring_status"],
            "model_score": new["model_score"],
        })

        section("6. Laporan JUMLAH EKSTREM (harus ISOLATION_FOREST_ANOMALY)")
        t_ext = datetime.now(UTC) + timedelta(minutes=2)
        r_ext = await ac.post("/api/v1/reports", json={
            "report_date": t_ext.isoformat(),
            "payment_method": "Cash",
            "sale_location": "Area Kampus",
            "notes": "jumlah botol sangat tinggi",
            "items": [{"product_id": product_id, "quantity": 100}],
        }, headers={"Authorization": f"Bearer {fl_token}"})
        ext = r_ext.json()
        dump("laporan ekstrem", {
            "id": ext["id"], "total_bottles": ext["total_bottles"],
            "is_flagged_anomaly": ext["is_flagged_anomaly"],
            "anomaly_reasons": ext["anomaly_reasons"],
            "scoring_status": ext["scoring_status"],
            "model_score": ext["model_score"],
        })

        section("7. GET detail laporan (cek field anomaly tampil di response)")
        detail = await ac.get(f"/api/v1/reports/{ext['id']}",
                              headers={"Authorization": f"Bearer {mgmt_token}"})
        d = detail.json()
        dump("GET /reports/{id}", {
            "id": d["id"], "is_flagged_anomaly": d["is_flagged_anomaly"],
            "anomaly_reasons": d["anomaly_reasons"], "scoring_status": d["scoring_status"],
            "model_version": d["model_version"], "anomaly_reason": d["anomaly_reason"],
        })
        assert d["anomaly_reason"]

    app.dependency_overrides.clear()
    await test_engine.dispose()
    print("\nSelesai.")


if __name__ == "__main__":
    asyncio.run(main())
