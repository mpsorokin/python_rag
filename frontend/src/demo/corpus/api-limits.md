# Public API Limits

## Request limits

The Standard plan allows 300 requests per minute per API key. The Business plan allows 1,500 requests per minute. Limits are counted in a sliding window and shared by all endpoints except file uploads.

## Exceeding a limit

When a limit is exceeded, the API returns status 429 with error code ORB-4290 and a Retry-After header in seconds. Clients should wait for the indicated time and then retry with exponential backoff. Repeating requests immediately extends the block by 30 seconds.

## Payload size

JSON request bodies are limited to 2 MB. File uploads accept up to 50 MB per file and are counted against a separate limit of 20 uploads per minute.

## Pagination

List endpoints return 50 items by default and at most 200 items per page. Cursors expire after 10 minutes. An expired cursor produces error code ORB-4100, and the client has to start from the first page.

## Webhooks

Webhook deliveries time out after 8 seconds. Failed deliveries are retried 6 times over 24 hours with growing intervals. After the last failure the endpoint is disabled and the owner receives an email.

## Deprecation

An API version is supported for 18 months after its successor is released. Deprecated endpoints return a Sunset header with the shutdown date.
