import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_dashboard_management_and_freelancer_flow(client: AsyncClient):
    # 1. Register Management + 2 Freelancers
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Admin",
            "email": "admin@test.com",
            "password": "password123",
            "role": "management",
        },
    )
    fl1_reg = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Andi",
            "email": "andi@test.com",
            "freelancer_code": "FL-001",
            "password": "password123",
            "role": "freelancer",
        },
    )
    fl2_reg = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Bima",
            "email": "bima@test.com",
            "freelancer_code": "FL-002",
            "password": "password123",
            "role": "freelancer",
        },
    )
    fl1_id = fl1_reg.json()["id"]
    fl2_id = fl2_reg.json()["id"]

    # 2. Login all 3
    admin_token = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.com", "password": "password123"},
        )
    ).json()["access_token"]
    andi_token = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "andi@test.com", "password": "password123"},
        )
    ).json()["access_token"]
    bima_token = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "bima@test.com", "password": "password123"},
        )
    ).json()["access_token"]

    admin_h = {"Authorization": f"Bearer {admin_token}"}
    andi_h = {"Authorization": f"Bearer {andi_token}"}
    bima_h = {"Authorization": f"Bearer {bima_token}"}

    # 3. Create 2 Products
    p1 = (
        await client.post(
            "/api/v1/products",
            json={"product_code": "PRD-001", "name": "Americano", "price": 10000},
            headers=admin_h,
        )
    ).json()["id"]
    p2 = (
        await client.post(
            "/api/v1/products",
            json={"product_code": "PRD-003", "name": "Aren Latte", "price": 16000},
            headers=admin_h,
        )
    ).json()["id"]

    # 4. Andi submits 2 reports:
    #    - July 2026: 2 Americano (20,000) -> APPROVED
    #    - August 2026: 5 Aren Latte (80,000) -> PENDING (must NOT count in KPI totals!)
    r1 = (
        await client.post(
            "/api/v1/reports",
            json={
                "report_date": "2026-07-05T10:00:00Z",
                "items": [{"product_id": p1, "quantity": 2}],
            },
            headers=andi_h,
        )
    ).json()["id"]
    await client.post(
        "/api/v1/reports",
        json={
            "report_date": "2026-08-10T10:00:00Z",
            "items": [{"product_id": p2, "quantity": 5}],
        },
        headers=andi_h,
    )

    # 5. Bima submits 1 report in August 2026: 5 Aren Latte (80,000) -> APPROVED
    r3 = (
        await client.post(
            "/api/v1/reports",
            json={
                "report_date": "2026-08-15T10:00:00Z",
                "items": [{"product_id": p2, "quantity": 5}],
            },
            headers=bima_h,
        )
    ).json()["id"]

    # Admin approves r1 & r3 (leaves r2 pending)
    await client.patch(
        f"/api/v1/reports/{r1}/verify",
        json={"status": "approved"},
        headers=admin_h,
    )
    await client.patch(
        f"/api/v1/reports/{r3}/verify",
        json={"status": "approved"},
        headers=admin_h,
    )

    # -------------------------------------------------------------
    # Test A: Management KPI (Approved only: 2+5=7 bottles, 20k+80k=100k)
    # -------------------------------------------------------------
    kpi_res = await client.get("/api/v1/dashboard/kpi", headers=admin_h)
    assert kpi_res.status_code == 200
    kpi = kpi_res.json()
    assert kpi["total_bottles"] == 7
    assert kpi["total_revenue"] == 100000
    assert kpi["freelancer_commission"] == 10000
    assert kpi["arloraka_revenue"] == 90000
    assert kpi["reports_total"] == 3
    assert kpi["approved_reports"] == 2
    assert kpi["pending_reports"] == 1

    # -------------------------------------------------------------
    # Test B: Annual Trend (12 months, empty months = 0)
    # -------------------------------------------------------------
    annual_res = await client.get(
        "/api/v1/dashboard/sales-trend/annual?year=2026", headers=admin_h
    )
    assert annual_res.status_code == 200
    annual = annual_res.json()
    assert len(annual["items"]) == 12
    assert annual["items"][0]["revenue"] == 0  # Jan
    assert annual["items"][6]["revenue"] == 20000  # Jul
    assert annual["items"][7]["revenue"] == 80000  # Aug

    # -------------------------------------------------------------
    # Test C: Monthly Trend Detail (July has 31 days, day 5 = 20,000)
    # -------------------------------------------------------------
    monthly_res = await client.get(
        "/api/v1/dashboard/sales-trend/monthly?year=2026&month=7", headers=admin_h
    )
    assert monthly_res.status_code == 200
    monthly = monthly_res.json()
    assert len(monthly["items"]) == 31
    assert monthly["items"][0]["revenue"] == 0  # Day 1
    assert monthly["items"][4]["revenue"] == 20000  # Day 5

    # -------------------------------------------------------------
    # Test D: Product Performance (sorted by bottles desc)
    # -------------------------------------------------------------
    prod_res = await client.get("/api/v1/dashboard/products", headers=admin_h)
    assert prod_res.status_code == 200
    prod_data = prod_res.json()
    assert prod_data["total_bottles"] == 7
    assert prod_data["total_revenue"] == 100000
    assert prod_data["items"][0]["product_name"] == "Aren Latte"
    assert prod_data["items"][0]["contribution_percent"] == 80.0
    assert prod_data["items"][1]["product_name"] == "Americano"
    assert prod_data["items"][1]["contribution_percent"] == 20.0

    # -------------------------------------------------------------
    # Test E: Freelancer Performance (Management only!)
    # -------------------------------------------------------------
    fl_forbidden = await client.get("/api/v1/dashboard/freelancers", headers=andi_h)
    assert fl_forbidden.status_code == 403

    fl_res = await client.get("/api/v1/dashboard/freelancers", headers=admin_h)
    assert fl_res.status_code == 200
    fl_data = fl_res.json()
    assert fl_data["items"][0]["freelancer_id"] == fl2_id
    assert fl_data["items"][0]["contribution_percent"] == 80.0
    assert fl_data["items"][1]["freelancer_id"] == fl1_id
    assert fl_data["items"][1]["contribution_percent"] == 20.0

    # -------------------------------------------------------------
    # Test F: Freelancer Personal Dashboard + Mock as_of_date
    # -------------------------------------------------------------
    # Before July ends (2026-07-20): July commission is 'estimated'
    me_mid = await client.get(
        "/api/v1/dashboard/me?as_of_date=2026-07-20", headers=andi_h
    )
    assert me_mid.status_code == 200
    me_mid_data = me_mid.json()
    assert me_mid_data["kpi"]["total_revenue"] == 20000  # Only Andi's approved!
    assert me_mid_data["recognized_commission_total"] == 0
    assert me_mid_data["estimated_commission_total"] == 2000

    # On/after July ends (2026-07-31): July commission is 'recognized'
    me_end = await client.get(
        "/api/v1/dashboard/me?as_of_date=2026-07-31", headers=andi_h
    )
    assert me_end.status_code == 200
    me_end_data = me_end.json()
    assert me_end_data["recognized_commission_total"] == 2000
    assert me_end_data["estimated_commission_total"] == 0
