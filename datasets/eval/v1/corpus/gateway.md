# Beacon gateway

## Surface API

The surface gateway accepts requests at /v4/observations. Each station has a quota of 240 reads per minute shared by all its vessels. Writes have a separate allowance of 18 requests per minute per vessel. A rejected write returns GW-88 with the delay in milliseconds in the Wait-Ms header. A retry before that delay expires counts against the next window. Reading a receipt uses the read quota. A status probe at /live is exempt from both limits.

## Bulk transfer

The gateway rejects request bodies larger than 32 MiB before forwarding them to the archive. Multipart transfer is available on /v4/parts. Each part is a separate write. Number parts starting at zero. Commit the transfer with one additional write. The gateway discards incomplete transfers after 25 minutes of inactivity. A commit returns a receipt, not a publication event. The gateway assembles the file before the archive checks its size. Compression of an individual part is unsupported.

## Permissions

An observation upload requires the obs.write scope. Receipt lookup requires obs.read. Tokens are station specific. GW-41 means the station in the token differs from the station in the path. Changing scopes cannot repair a station mismatch.

## Pagination

A page contains 80 observations by default and at most 320. Page cursors expire after 7 minutes. On GW-19 restart from the last recorded observation time and discard duplicates by observation ID. Never reuse a cursor across stations.
