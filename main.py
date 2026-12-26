import asyncio
import json
import logging
import sys
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
            "order_id": getattr(record, "order_id", None),
        }, ensure_ascii=False)


logger = logging.getLogger("coffee")
logger.setLevel(logging.INFO)
logger.handlers.clear()
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logger.addHandler(handler)
logger.propagate = False

app = FastAPI()
PRICES = {"espresso": 150, "cappuccino": 220, "tea": 120}
orders = {}

HTTP_REQUESTS = Counter(
    "http_requests_total", "Number of HTTP requests", ["method", "path", "status"]
)
HTTP_DURATION = Histogram(
    "http_request_duration_seconds", "HTTP request duration in seconds",
    ["method", "path"], buckets=(0.005, 0.01, 0.05, 0.1, 0.2, 0.21, 0.25, 0.5, 1, 2.5, 5),
)
ORDERS_CREATED = Counter("orders_created_total", "Number of orders created", ["drink"])
ORDERS_IN_PROGRESS = Gauge("orders_in_progress", "Orders in progress")

# Initialize series before the first Prometheus scrape.
for path, status in (("/orders", "201"), ("/orders/{order_id}/complete", "200")):
    HTTP_REQUESTS.labels(method="POST", path=path, status=status)
    HTTP_DURATION.labels(method="POST", path=path)
for drink in PRICES:
    ORDERS_CREATED.labels(drink=drink)


class OrderRequest(BaseModel):
    drink: Literal["espresso", "cappuccino", "tea"]
    quantity: int = Field(strict=True, ge=1, le=10)


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    if request.url.path in {"/metrics", "/health"}:
        return await call_next(request)

    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        path = route.path if route is not None else "unmatched"
        HTTP_REQUESTS.labels(request.method, path, str(status_code)).inc()
        HTTP_DURATION.labels(request.method, path).observe(time.perf_counter() - start)


@app.post("/orders", status_code=201)
async def create_order(data: OrderRequest):
    order_id = str(uuid4())
    # Payment always succeeds and takes 200 ms.
    await asyncio.sleep(0.2)
    order = {
        "id": order_id,
        "drink": data.drink,
        "quantity": data.quantity,
        "total": PRICES[data.drink] * data.quantity,
        "status": "in_progress",
    }
    orders[order_id] = order
    ORDERS_CREATED.labels(drink=data.drink).inc()
    ORDERS_IN_PROGRESS.inc()
    logger.info("order_created", extra={"order_id": order_id})
    return order


@app.post("/orders/{order_id}/complete")
async def complete_order(order_id: str):
    order = orders.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if order["status"] == "completed":
        raise HTTPException(status_code=409, detail="Order already completed")
    order["status"] = "completed"
    ORDERS_IN_PROGRESS.dec()
    logger.info("order_completed", extra={"order_id": order_id})
    return order


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
