"""Ringkasan naratif dashboard berbasis Generative AI.

Membangun konteks ringkas dari data dashboard manajemen, lalu meminta narasi
kepada LLM API yang kompatibel dengan chat-completions. Jika LLM tidak
dikonfigurasi atau gagal, sistem otomatis memakai ringkasan berbasis template
sehingga endpoint tidak pernah gagal hanya karena API eksternal bermasalah.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Anda adalah asisten analis bisnis untuk Arloraka Coffee. Tulis ringkasan "
    "performa penjualan dalam Bahasa Indonesia yang jelas dan ringkas untuk "
    "manajemen. Gunakan hanya angka yang diberikan. Jangan mengarang data. "
    "Tulis 3-5 kalimat mengalir dalam satu paragraf tanpa markdown, tanpa "
    "bullet, tanpa judul, dan tanpa emoji."
)


def _num(value: int | float) -> str:
    """Format angka dengan pemisah ribuan gaya Indonesia (titik)."""
    if isinstance(value, float):
        return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(value):,}".replace(",", ".")


def _rupiah(value: int) -> str:
    return f"Rp{_num(value)}"


def _percent(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + "%"


def build_context(
    *,
    period_label: str,
    kpi: dict[str, Any],
    top_products: list[dict[str, Any]],
    top_freelancers: list[dict[str, Any]],
    anomaly_reports: int,
    total_freelancers: int,
    best_month: dict[str, Any] | None,
) -> dict[str, Any]:
    """Susun konteks ringkas (hanya angka penting) untuk prompt maupun template."""
    return {
        "period_label": period_label,
        "total_bottles": kpi["total_bottles"],
        "total_revenue": kpi["total_revenue"],
        "freelancer_commission": kpi["freelancer_commission"],
        "arloraka_revenue": kpi["arloraka_revenue"],
        "reports_total": kpi["reports_total"],
        "approved_reports": kpi["approved_reports"],
        "pending_reports": kpi["pending_reports"],
        "rejected_reports": kpi["rejected_reports"],
        "revision_reports": kpi["revision_reports"],
        "anomaly_reports": anomaly_reports,
        "total_freelancers": total_freelancers,
        "top_products": top_products[:3],
        "top_freelancers": top_freelancers[:3],
        "best_month": best_month,
    }


def build_highlights(ctx: dict[str, Any]) -> list[str]:
    """Poin penting deterministik (selalu akurat, tidak bergantung pada LLM)."""
    highlights: list[str] = []

    if ctx["approved_reports"] == 0:
        highlights.append(
            f"Belum ada laporan disetujui pada {ctx['period_label']}."
        )
        if ctx["pending_reports"]:
            highlights.append(
                f"{_num(ctx['pending_reports'])} laporan masih menunggu verifikasi."
            )
        return highlights

    highlights.append(
        f"{_num(ctx['total_bottles'])} botol terjual dari "
        f"{_num(ctx['approved_reports'])} laporan disetujui, omzet {_rupiah(ctx['total_revenue'])}."
    )
    highlights.append(
        f"Komisi freelancer {_rupiah(ctx['freelancer_commission'])}; "
        f"pendapatan Arloraka {_rupiah(ctx['arloraka_revenue'])}."
    )

    if ctx["top_products"]:
        p = ctx["top_products"][0]
        highlights.append(
            f"Produk terlaris: {p['name']} ({_num(p['bottles'])} botol, "
            f"{_percent(p['share'])} omzet)."
        )
    if ctx["top_freelancers"]:
        f = ctx["top_freelancers"][0]
        highlights.append(
            f"Kontributor terbesar: {f['name']} dengan omzet {_rupiah(f['revenue'])} "
            f"({_percent(f['share'])})."
        )
    if ctx["best_month"]:
        bm = ctx["best_month"]
        highlights.append(
            f"Bulan terbaik: {bm['label']} dengan omzet {_rupiah(bm['revenue'])}."
        )
    if ctx["anomaly_reports"]:
        highlights.append(
            f"{_num(ctx['anomaly_reports'])} laporan ditandai anomali AI dan perlu ditinjau."
        )
    if ctx["pending_reports"]:
        highlights.append(
            f"{_num(ctx['pending_reports'])} laporan menunggu verifikasi."
        )
    return highlights


def template_summary(ctx: dict[str, Any]) -> str:
    """Ringkasan naratif berbasis template (fallback tanpa LLM)."""
    if ctx["approved_reports"] == 0:
        parts = [
            f"Pada {ctx['period_label']}, belum ada laporan penjualan yang disetujui."
        ]
        if ctx["pending_reports"]:
            parts.append(
                f"Terdapat {_num(ctx['pending_reports'])} laporan yang masih menunggu "
                "verifikasi manajemen."
            )
        else:
            parts.append(
                "Belum ada aktivitas penjualan yang tercatat pada periode ini."
            )
        return " ".join(parts)

    sentences = [
        f"Pada {ctx['period_label']}, Arloraka Coffee mencatat {_num(ctx['total_bottles'])} "
        f"botol terjual dari {_num(ctx['approved_reports'])} laporan yang disetujui, "
        f"dengan total omzet {_rupiah(ctx['total_revenue'])}.",
        f"Komisi freelancer sebesar {_rupiah(ctx['freelancer_commission'])}, sedangkan "
        f"pendapatan Arloraka mencapai {_rupiah(ctx['arloraka_revenue'])}.",
    ]

    if ctx["top_products"]:
        p = ctx["top_products"][0]
        sentences.append(
            f"Produk terlaris adalah {p['name']} dengan {_num(p['bottles'])} botol "
            f"atau {_percent(p['share'])} dari total omzet."
        )
    if ctx["top_freelancers"]:
        f = ctx["top_freelancers"][0]
        sentences.append(
            f"Freelancer dengan kontribusi terbesar adalah {f['name']} dengan omzet "
            f"{_rupiah(f['revenue'])} ({_percent(f['share'])})."
        )
    if ctx["best_month"]:
        bm = ctx["best_month"]
        sentences.append(
            f"Performa terbaik terjadi pada {bm['label']} dengan omzet {_rupiah(bm['revenue'])}."
        )

    tail: list[str] = []
    if ctx["pending_reports"]:
        tail.append(f"{_num(ctx['pending_reports'])} laporan menunggu verifikasi")
    if ctx["anomaly_reports"]:
        tail.append(f"{_num(ctx['anomaly_reports'])} laporan ditandai anomali AI")
    if tail:
        sentences.append(
            "Perlu perhatian manajemen: " + ", ".join(tail) + "."
        )

    return " ".join(sentences)


def _build_user_prompt(ctx: dict[str, Any]) -> str:
    """Prompt berisi data ringkas yang harus diringkas (JSON agar tidak ambigu)."""
    payload = {
        "periode": ctx["period_label"],
        "botol_terjual": ctx["total_bottles"],
        "omzet_total": ctx["total_revenue"],
        "komisi_freelancer": ctx["freelancer_commission"],
        "pendapatan_arloraka": ctx["arloraka_revenue"],
        "laporan_disetujui": ctx["approved_reports"],
        "laporan_menunggu": ctx["pending_reports"],
        "laporan_ditolak": ctx["rejected_reports"],
        "laporan_revisi": ctx["revision_reports"],
        "laporan_anomali_ai": ctx["anomaly_reports"],
        "jumlah_freelancer": ctx["total_freelancers"],
        "produk_terlaris": [
            {
                "nama": p["name"],
                "botol": p["bottles"],
                "omzet": p["revenue"],
                "kontribusi_persen": p["share"],
            }
            for p in ctx["top_products"]
        ],
        "freelancer_teratas": [
            {
                "nama": f["name"],
                "omzet": f["revenue"],
                "kontribusi_persen": f["share"],
            }
            for f in ctx["top_freelancers"]
        ],
        "bulan_terbaik": ctx["best_month"],
    }
    return (
        "Buat ringkasan naratif performa penjualan berdasarkan data berikut:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


async def _call_llm(ctx: dict[str, Any]) -> str:
    """Panggil LLM API chat-completions. Melempar exception jika gagal."""
    base_url = settings.llm_base_url.rstrip("/")
    response = await _post_chat_completion(base_url, ctx)
    content = response.get("choices", [{}])[0].get("message", {}).get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Respons LLM tidak berisi teks ringkasan.")
    return content.strip()


async def _post_chat_completion(base_url: str, ctx: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(ctx)},
        ],
        "temperature": 0.3,
        "max_tokens": 400,
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=settings.llm_timeout) as client:
        response = await client.post(
            f"{base_url}/chat/completions", json=payload, headers=headers
        )
        response.raise_for_status()
        return response.json()


def llm_configured() -> bool:
    """True jika ketiga setting LLM terisi."""
    return bool(
        settings.llm_api_key.strip()
        and settings.llm_base_url.strip()
        and settings.llm_model.strip()
    )


async def generate_summary(
    ctx: dict[str, Any],
) -> tuple[str, list[str], str, str | None]:
    """Hasilkan (summary, highlights, source, model).

    Selalu mengembalikan hasil: memakai LLM bila tersedia dan berhasil, atau
    fallback template bila tidak dikonfigurasi / gagal.
    """
    highlights = build_highlights(ctx)

    if not llm_configured():
        return template_summary(ctx), highlights, "template", None

    try:
        summary = await _call_llm(ctx)
        return summary, highlights, "llm", settings.llm_model
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        logger.warning(
            "Generative summary fallback ke template (%s): %s", type(exc).__name__, exc
        )
        return template_summary(ctx), highlights, "template", None


def now_utc() -> datetime:
    return datetime.now(UTC)
