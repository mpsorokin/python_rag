# Orbita Python SDK Reference

The `orbita` package wraps the public API. All methods are asynchronous and raise `OrbitaError` on failure.

## fetch_catalog

`fetch_catalog(category, limit=50)` returns one page of products. It never retries on its own.

## fetch_catalog_all

`fetch_catalog_all(category)` follows cursors and yields every product. It waits 200 ms between pages to stay within the request limit.

## fetch_orders

`fetch_orders(since)` returns orders changed after the given moment. The moment must lie within the last 90 days.

## submit_order

`submit_order(order, idempotency_key)` creates an order. Calling it again with the same key within 24 hours returns the first result and does not create a duplicate.

## cancel_order

`cancel_order(order_id)` works until the order is handed to the courier. Later it raises `OrderLockedError`.

## verify_webhook

`verify_webhook(body, signature)` checks the HMAC-SHA256 signature of an incoming delivery. It rejects deliveries older than 5 minutes.

## with_timeout

`with_timeout(seconds)` returns a copy of the client with another timeout. The default is 10 seconds.

## ORBITA_MAX_CONNECTIONS

The `ORBITA_MAX_CONNECTIONS` environment variable limits the connection pool. The default is 20.
