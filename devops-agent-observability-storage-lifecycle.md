# DevOps Agent --- Observability Storage Lifecycle

**Status:** Design note / future infrastructure work\
**Scope:** Prometheus metrics, Loki logs, Kubernetes persistent volumes,
and long-term object storage.

## 1. Problem

Persistent storage is not unlimited. Prometheus and Loki can fill their
PersistentVolumeClaims (PVCs) as metrics and logs accumulate.

A production design needs to address four separate concerns:

1.  **Retention:** How long should data remain available?
2.  **Capacity:** How do we prevent local disks/PVCs from filling?
3.  **Long-term storage:** Where should older data live?
4.  **Recovery:** How do we recover data after accidental deletion or
    storage failure?

These concerns are related, but they are not interchangeable. Retention
deletes expired data; archival preserves data elsewhere; backups provide
a recovery copy.

## 2. Existing infrastructure

The current local observability stack includes:

-   **Prometheus:** Scrapes and stores metrics in its TSDB.
-   **node-exporter:** Exposes host-level metrics such as CPU, memory,
    disk and network.
-   **kube-state-metrics:** Exposes Kubernetes object state, such as
    Pods, Deployments and Nodes.
-   **Grafana Alloy:** Collects and forwards logs (and can collect other
    telemetry).
-   **Loki:** Ingests and stores logs.
-   **Grafana:** Queries and visualizes Prometheus and Loki.
-   **Kubernetes PVCs / PersistentVolumes:** Provide persistent disk
    storage to stateful components.

The previously recorded configuration included: - Prometheus retention:
7 days. - Loki single-binary deployment. - Loki PVC: `storage-loki-0`, 3
GiB. - A Prometheus PVC was previously recorded as 256 MiB; verify the
current PVC and mounted volume size before relying on that value.

A PVC makes data persistent across pod restarts/rescheduling, but it
does not provide unlimited capacity or, by itself, a backup.

## 3. Retention and capacity controls

### Prometheus

Prometheus stores scraped samples in its local TSDB.

Retention can be constrained by time and by size:

``` yaml
spec:
  retention: 7d
  retentionSize: 80GB
```

The values above are illustrative, not a proposed setting for the
current small local cluster. `retentionSize` should be set below the
actual available disk capacity, leaving headroom for the WAL, compaction
and filesystem overhead. A size limit is a retention safeguard, not a
guarantee that the PVC can never fill.

### Loki

Loki supports retention policies through its Compactor. Retention must
be configured explicitly. With filesystem-backed storage, Loki's chunks
and index data consume local disk. With object storage configured, Loki
can store chunks and index data in an S3-compatible object store.

Loki retention is not the same as exporting old files from a PVC using a
scheduled cleanup script. Loki should manage its own storage lifecycle
through its supported configuration.

## 4. Long-term metrics storage: Thanos or Mimir

Prometheus's local TSDB is suitable for recent metrics, but it is not
itself an S3 archival system.

Two common approaches are:

### Option A --- Thanos

-   Prometheus continues scraping and writing to its local TSDB.
-   Thanos Sidecar works alongside Prometheus.
-   The Sidecar uploads completed TSDB blocks to object storage, such as
    S3 or an S3-compatible service.
-   Thanos Query can query recent local data and historical blocks in
    object storage.

Conceptual flow:

``` text
Exporters
   |
   v
Prometheus (local TSDB / PVC)
   |
   +----> Thanos Sidecar ----> S3-compatible object storage
                                  |
                                  v
                             Thanos Query
```

Thanos is a way to retain and query historical Prometheus metrics beyond
the local TSDB retention window.

Documentation: - https://thanos.io/tip/components/sidecar/ -
https://thanos.io/

### Option B --- Grafana Mimir

-   Prometheus sends samples using remote write.
-   Mimir receives and stores metrics.
-   Mimir uses object storage for long-term metric blocks.
-   Grafana queries Mimir.

Documentation: - https://grafana.com/docs/mimir/latest/ -
https://grafana.com/docs/mimir/latest/configure/configure-object-storage-backend/

Thanos and Mimir are alternative architectural approaches; they are not
both required.

## 5. Long-term log storage: Loki + object storage

Loki can use S3-compatible object storage for log chunks and index data.

Conceptual flow:

``` text
Kubernetes container logs
          |
          v
      Grafana Alloy
          |
          v
         Loki
          |
          v
   S3-compatible object storage
```

In this design: - Alloy continues collecting and forwarding logs. - Loki
remains the log ingestion and query system. - Object storage holds log
data beyond the capacity of a small local PVC. - Loki's Compactor
applies configured retention and removes expired data.

This is not simply a periodic copy of old PVC files to S3. Loki must be
configured to use object storage as its supported backend.

Documentation: -
https://grafana.com/docs/loki/latest/configure/storage/ -
https://grafana.com/docs/loki/latest/operations/storage/retention/

## 6. Hot storage vs. historical storage

A useful model is to separate recent, frequently queried data from
longer-term historical data.

  -----------------------------------------------------------------------
  Data                    Recent / hot storage    Historical storage
  ----------------------- ----------------------- -----------------------
  Metrics                 Prometheus local TSDB   Thanos + S3, or Mimir +
                                                  object storage

  Logs                    Loki                    Loki + S3-compatible
                                                  object storage
  -----------------------------------------------------------------------

Illustrative retention targets (not current settings): - Recent metrics:
7 days locally. - Historical metrics: 30--90 days or longer in object
storage. - Recent logs: 7--14 days. - Historical logs: 30--90 days or
longer in object storage.

Actual retention should be chosen based on disk capacity, ingestion
rate, query needs, cost and operational requirements.

## 7. Monitoring storage capacity

The monitoring stack should monitor its own storage.

Example alert thresholds:

  -----------------------------------------------------------------------
  PVC usage               Example severity        Meaning
  ----------------------- ----------------------- -----------------------
  Above 70%               Warning                 Review growth and
                                                  remaining capacity

  Above 85%               Critical                Capacity action may be
                                                  needed soon

  Near 100%               Emergency               Risk of ingestion
                                                  failures or service
                                                  disruption
  -----------------------------------------------------------------------

These are example thresholds, not universal defaults. Alert on both
PVC/filesystem usage and available bytes. Also monitor ingestion
failures, Prometheus TSDB/WAL health, Loki ingestion errors, and
object-storage errors.

Possible responses: - Check whether ingestion has unexpectedly
increased. - Verify retention configuration is active and working. -
Expand the PVC if the storage class supports expansion. - Reduce
retention if appropriate. - Move supported long-term data to object
storage. - Investigate abnormal labels/cardinality or excessive log
volume.

Do not rely on cleanup scripts that manually delete files inside
Prometheus or Loki data directories. Use each system's supported
retention and storage mechanisms.

## 8. Retention vs. archival vs. backup

These terms mean different things:

-   **Retention:** Keep data for a defined period, then expire it.
-   **Archival / long-term storage:** Keep older data in a storage
    backend such as S3, potentially still queryable through Thanos or
    Loki.
-   **Backup:** Maintain a recoverable copy so data can be restored
    after deletion, corruption or failure.

Object storage is not automatically a backup. A retention policy can
also delete data from object storage. Backup and recovery requirements
need their own design, including access controls, versioning or
replication where appropriate, and tested restore procedures.

## 9. Components and their responsibilities

  -----------------------------------------------------------------------
  Component                           Responsibility
  ----------------------------------- -----------------------------------
  Prometheus                          Scrape, ingest, query and locally
                                      retain metrics

  Loki                                Ingest, query and retain logs

  Alloy                               Collect and forward telemetry

  PVC / PV                            Persistent Kubernetes-attached
                                      storage

  S3-compatible object storage        Durable object storage for
                                      historical data

  Thanos                              Upload and query historical
                                      Prometheus TSDB blocks

  Mimir                               Horizontally scalable metrics
                                      backend with object storage

  Loki Compactor                      Apply Loki retention and manage
                                      index/chunk lifecycle

  Grafana                             Query and visualize the data
                                      sources
  -----------------------------------------------------------------------

## 10. Design decisions to revisit

-   [ ] Verify actual Prometheus and Loki PVC sizes and storage classes.
-   [ ] Confirm current Prometheus time and size retention settings.
-   [ ] Confirm Loki retention is configured and inspect its current
    storage schema/backend.
-   [ ] Decide how long recent metrics and logs must remain locally
    queryable.
-   [ ] Decide whether historical metrics need to remain queryable;
    evaluate Thanos vs. Mimir.
-   [ ] Decide whether Loki should use S3-compatible object storage.
-   [ ] Select an S3-compatible backend appropriate for the environment
    (cloud S3 or a self-hosted option).
-   [ ] Add PVC capacity and ingestion-health alerts.
-   [ ] Define backup, deletion protection and restore requirements
    separately from retention.
-   [ ] Estimate storage requirements from actual ingestion volume
    before selecting retention periods and capacity.

## Key takeaway

The current stack already has persistent storage for metrics and logs.
The missing design decision is not "how do we add persistence?" but "how
do we manage finite local capacity and retain older data?"

A common architecture is:

``` text
METRICS
Exporters -> Prometheus (local TSDB)
                     |
                     v
              Thanos Sidecar
                     |
                     v
              S3-compatible storage
                     |
                     v
                Thanos Query

LOGS
Kubernetes -> Alloy -> Loki -> S3-compatible storage
                           (with Loki retention)
```

This is a proposed direction for evaluation, not a description of
components already deployed in the cluster.
