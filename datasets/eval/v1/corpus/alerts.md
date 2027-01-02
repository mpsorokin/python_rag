# Beacon notification service

## Subscriptions

Each station may register up to six callback addresses. Register an HTTPS address and confirm the challenge within 120 seconds. Unconfirmed subscriptions expire automatically. A callback receives publication events only. Receipt creation does not trigger a callback.

## Delivery

A callback must return HTTP 204 within 5 seconds. After a failed attempt the service retries after 1, 3 and 9 minutes respectively, measured from the preceding failure. After the last failure the service pauses the subscription. The station owner can resume it in the console. Resuming does not replay missed events.

## Operator inbox

Inbox alerts survive for 14 days. The notification service groups ST-52 alerts by station for 10 minutes from the first alert. A repeat within that interval updates the counter but sends no new message. Acknowledging an inbox message does not acknowledge the station alert.
