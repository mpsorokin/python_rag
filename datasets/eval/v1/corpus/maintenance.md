# Maintenance handbook

## Station updates

Update one shore station at a time. The routine maintenance window is Wednesday from 03:00 to 04:00 UTC. Drain the spool before rebooting. Do not start an update while the radio route is active. The station must receive two successful polls before the next station can be updated. An unsuccessful update rolls back automatically after 11 minutes.

## Buoy updates

A BR-6 firmware update requires at least 50% battery and an empty measurement buffer. Firmware updates preserve calibration. The station sends the image over the normal link only. Pause polling for exactly one cycle after installation.

## Archive repairs

Only the archive duty engineer may start a tape repair. During repair the archive accepts new uploads but postpones restores. A repair lasting over 90 minutes requires a notice on the status page.
