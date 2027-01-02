# Beacon Python client 4.2

## Timeouts

The default read timeout is 9 seconds. Set read_deadline on the client to override it for subsequent reads. Existing requests keep their old deadline. Setting read_deadline to zero disables reads entirely.

## Uploads

send_log splits files into 8 MiB parts and commits the transfer once. The method is synchronous. On GW-88 it waits for Wait-Ms and tries the failed write twice more. No other gateway error triggers an automatic retry. On interruption resume_log needs the local transfer handle and the original file. Calling send_log again starts a separate transfer.

## Streaming

watch_receipts yields receipts in arrival order. Reconnection replays the last 16 receipts. Deduplicate using the pair of receipt ID and revision. The iterator emits a heartbeat every 20 seconds of silence. Heartbeats have no receipt ID.

## Local cache

The client keeps the last 12 station profiles in memory. A profile expires 90 seconds after retrieval. clear_profiles removes all profiles without closing open connections. Observation data never enters the profile cache.
