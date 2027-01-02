# Shore station operations

## Intake

A station polls each buoy every two minutes. It can drain at most 24 observations per buoy in one poll. The station acknowledges observations only after a successful disk flush. When storage is full the station stops polling and raises ST-52. Free at least 3 GiB and acknowledge the alert to restart polling. Deleting a local log without exporting it first is prohibited.

## Clock

Station clocks synchronize with the harbor time source every 15 minutes. A clock offset above 3 seconds places incoming data in quarantine. After synchronization an operator must release quarantined observations manually. ST-36 indicates that the harbor time source has been unreachable for an hour.

## Spool

The station stores unexported logs for up to 72 hours. After a successful export it retains a local copy for another 6 hours. An export is successful when the archive issues a receipt. A delayed publication does not restart the local retention timer.

## Backup link

After four consecutive failed satellite probes the station switches to radio. Probes run once every 30 seconds. Radio carries receipts and alerts only. The first successful satellite probe restores the normal route.
