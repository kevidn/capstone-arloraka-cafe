import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_private_proof_access_and_report_history(client: AsyncClient):
    # Setup admin + 2 freelancers
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Admin",
            "email": "adm@test.com",
            "password": "password123",
            "role": "management",
        },
    )
    fl1 = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "name": "Andi",
                "email": "andi2@test.com",
                "password": "password123",
                "role": "freelancer",
            },
        )
    ).json()
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Bima",
            "email": "bima2@test.com",
            "password": "password123",
            "role": "freelancer",
        },
    )

    adm_t = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "adm@test.com", "password": "password123"},
        )
    ).json()["access_token"]
    andi_t = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "andi2@test.com", "password": "password123"},
        )
    ).json()["access_token"]
    bima_t = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "bima2@test.com", "password": "password123"},
        )
    ).json()["access_token"]

    adm_h = {"Authorization": f"Bearer {adm_t}"}
    andi_h = {"Authorization": f"Bearer {andi_t}"}
    bima_h = {"Authorization": f"Bearer {bima_t}"}

    prod_id = (
        await client.post(
            "/api/v1/products",
            json={"name": "Latte Test", "price": 13000},
            headers=adm_h,
        )
    ).json()["id"]

    # 1. Create report with payment_method, sale_location, notes
    rep = (
        await client.post(
            "/api/v1/reports",
            json={
                "report_date": "2026-08-10T09:00:00Z",
                "payment_method": "QRIS",
                "sale_location": "Area Kampus",
                "notes": "Event BEM",
                "items": [{"product_id": prod_id, "quantity": 4}],
            },
            headers=andi_h,
        )
    ).json()
    rep_id = rep["id"]
    assert rep["payment_method"] == "QRIS"
    assert rep["sale_location"] == "Area Kampus"
    assert len(rep["histories"]) == 1
    assert rep["histories"][0]["action"] == "created"

    # 2. Upload proof & verify JWT protection (no public /uploads!)
    up = await client.post(
        f"/api/v1/reports/{rep_id}/proofs",
        files={"file": ("bukti.png", b"fake-png-bytes", "image/png")},
        headers=andi_h,
    )
    assert up.status_code == 201
    proof_id = up.json()["id"]

    # Unauthenticated -> 401
    no_auth = await client.get(f"/api/v1/reports/{rep_id}/proofs/{proof_id}")
    assert no_auth.status_code == 401

    # Other freelancer (Bima) -> 403 Forbidden
    other_fl = await client.get(
        f"/api/v1/reports/{rep_id}/proofs/{proof_id}", headers=bima_h
    )
    assert other_fl.status_code == 403

    # Owner (Andi) -> 200 OK
    owner_dl = await client.get(
        f"/api/v1/reports/{rep_id}/proofs/{proof_id}", headers=andi_h
    )
    assert owner_dl.status_code == 200
    assert owner_dl.content == b"fake-png-bytes"

    # Management -> 200 OK
    adm_dl = await client.get(
        f"/api/v1/reports/{rep_id}/proofs/{proof_id}", headers=adm_h
    )
    assert adm_dl.status_code == 200

    # 3. Verify -> Revision -> Revised -> Approved, check full history timeline
    await client.patch(
        f"/api/v1/reports/{rep_id}/verify",
        json={"status": "revision", "revision_notes": "Cek qty"},
        headers=adm_h,
    )
    await client.put(
        f"/api/v1/reports/{rep_id}/revision",
        json={
            "payment_method": "Transfer",
            "sale_location": "Area Kampus",
            "notes": "Sudah diperbaiki",
            "items": [{"product_id": prod_id, "quantity": 5}],
        },
        headers=andi_h,
    )
    approved = (
        await client.patch(
            f"/api/v1/reports/{rep_id}/verify",
            json={"status": "approved", "revision_notes": "OK"},
            headers=adm_h,
        )
    ).json()
    actions = [h["action"] for h in approved["histories"]]
    assert actions == ["created", "verified", "revised", "verified"]
    assert approved["payment_method"] == "Transfer"

    # 4. Sales Target CRUD & achievement calculation
    t_res = await client.post(
        "/api/v1/targets",
        json={
            "year": 2026,
            "month": 8,
            "freelancer_id": fl1["id"],
            "target_bottles": 10,
        },
        headers=adm_h,
    )
    assert t_res.status_code == 201
    t_data = t_res.json()
    assert t_data["actual_bottles"] == 5
    assert t_data["achievement_percent"] == 50.0

    # Freelancer sees own target
    fl_targets = (
        await client.get("/api/v1/targets?year=2026&month=8", headers=andi_h)
    ).json()
    assert len(fl_targets) == 1
    assert fl_targets[0]["achievement_percent"] == 50.0

    # 5. Management Monthly Commission Recap with mock as_of_date
    recap_mid = (
        await client.get(
            "/api/v1/dashboard/commissions/monthly?year=2026&month=8&as_of_date=2026-08-15",
            headers=adm_h,
        )
    ).json()
    assert recap_mid["recognition_status"] == "estimated"
    assert recap_mid["total_bottles"] == 5
    assert recap_mid["total_commission"] == 6500

    recap_end = (
        await client.get(
            "/api/v1/dashboard/commissions/monthly?year=2026&month=8&as_of_date=2026-08-31",
            headers=adm_h,
        )
    ).json()
    assert recap_end["recognition_status"] == "recognized"

    # 6. Management toggles Freelancer active/inactive
    deact = await client.patch(
        f"/api/v1/auth/users/{fl1['id']}",
        json={"is_active": False},
        headers=adm_h,
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    # Deactivated user can no longer access protected endpoints
    blocked = await client.get("/api/v1/auth/me", headers=andi_h)
    assert blocked.status_code == 403
