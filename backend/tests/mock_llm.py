"""Mock LLM API (chat-completions) untuk menguji jalur Generative AI.

Meniru endpoint ``POST /v1/chat/completions`` agar backend bisa diuji tanpa
memanggil provider LLM sungguhan.
"""

from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="Mock LLM")

REPLY = (
    "Sepanjang periode ini Arloraka Coffee menunjukkan performa penjualan yang sehat "
    "dengan pertumbuhan omzet yang stabil. Produk utama menjadi penyumbang terbesar "
    "pendapatan, sementara komisi freelancer tetap terkendali di kisaran sepuluh persen. "
    "Manajemen disarankan menindaklanjuti laporan yang masih menunggu verifikasi dan "
    "meninjau transaksi yang ditandai anomali oleh sistem AI."
)


@app.post("/v1/chat/completions")
def chat_completions(body: dict) -> dict:
    return {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "model": body.get("model", "mock-model"),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": REPLY},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 80, "total_tokens": 180},
    }
