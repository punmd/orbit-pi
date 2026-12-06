"""Broker execution adapters (Paper mode default + Live HTTP Bridge adapter)."""
from typing import Any, Dict
import httpx


async def execute_order(
    mode: str,
    broker_url: str,
    broker_key: str,
    order_payload: Dict[str, Any],
) -> Dict[str, Any]:
    if mode.upper() != "LIVE":
        return {
            "mode": "PAPER",
            "status": "FILLED_SIMULATED",
            "order": order_payload,
        }

    if not broker_url:
        raise RuntimeError("BROKER_API_URL must be configured for LIVE mode")

    headers = {"Content-Type": "application/json"}
    if broker_key:
        headers["Authorization"] = f"Bearer {broker_key}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(broker_url, json=order_payload, headers=headers)
        resp.raise_for_status()
        return {"mode": "LIVE", "status": "SUBMITTED", "broker_response": resp.json()}
