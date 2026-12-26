import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

BASE_URL = "http://localhost:8000"


def call(path, data=None, method="POST", expected=200):
    body = json.dumps(data).encode() if data is not None else None
    request = Request(BASE_URL + path, data=body, method=method,
                      headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        result = json.loads(response.read())
        assert response.status == expected, (method, path, response.status, result)
        print(f"{method} {path} -> {response.status}: {json.dumps(result)}", flush=True)
        return result


assert call("/health", method="GET") == {"status": "ok"}
orders = []
for drink, quantity, total in [
    ("espresso", 2, 300), ("cappuccino", 3, 660), ("tea", 1, 120),
    ("espresso", 1, 150), ("tea", 4, 480),
]:
    order = call("/orders", {"drink": drink, "quantity": quantity}, expected=201)
    UUID(order["id"])
    assert order["total"] == total and order["status"] == "in_progress"
    orders.append(order)
    time.sleep(3)

for order in orders[:3]:
    result = call(f"/orders/{order['id']}/complete")
    assert result["status"] == "completed"
    time.sleep(3)

call("/orders", {"drink": "tea", "quantity": 11}, expected=422)
call("/orders/00000000-0000-0000-0000-000000000000/complete", expected=404)
call(f"/orders/{orders[0]['id']}/complete", expected=409)
print(f"COMPLETED_ORDER_ID={orders[0]['id']}", flush=True)
