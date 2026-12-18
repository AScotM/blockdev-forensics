# blockdev-forensics 0.3.0

Inspect Linux block devices, follow their backing devices, compare storage snapshots and measure I/O from kernel counters. The CLI runs from a single file with Python 3.9+ and the standard library. It reads kernel interfaces and writes only requested reports and snapshots.

## Quick start

```bash
python3 main.py
python3 main.py tree
python3 main.py topology --device dm-0
python3 main.py geometry
python3 main.py details --device '^vd[a-z]$' --json
python3 main.py scan --json
python3 main.py csv --output devices.csv
```

Use a kernel name such as vda or a regular expression matching kernel names and device-mapper aliases. Exact kernel names take priority. A filtered tree includes descendants and lists the backing chain. The scan JSON filter limits the devices map. Its top-level mounts list still covers the current mount namespace. Use details for a device-only JSON report. Use --no-color before the command to disable ANSI styling.

## Monitoring

```bash
python3 main.py diagnose --severity warning --fail-on warning --json
python3 main.py sample --interval 2 --json
python3 main.py dashboard --interval 2 --count 10
```

The display threshold defaults to info. The optional --fail-on threshold applies independently to all findings on selected devices. Use warning or critical. The dashboard runs continuously when count is zero.

| Diagnose exit status | Meaning |
| --- | --- |
| 0 | Collection succeeded and no configured failure threshold was reached |
| 1 | Incomplete collection, no matching devices or operational error |
| 2 | Warning threshold reached, or invalid CLI arguments from argparse |
| 3 | Critical finding reached the configured threshold |
| 130 | Interrupted |

A matching alert takes precedence over incomplete collection. Check stderr for collection issues. Completeness covers device identity, capacity, diskstats availability, mount table availability and MD degradation counts across the host. Optional sysfs attributes and udev metadata may be absent. An invisible or empty block class stops discovery. Run in the host or VM with access to /sys/class/block, /proc/diskstats and /proc/self/mountinfo.

Sampling uses elapsed monotonic time and 512-byte accounting sectors. JSON reports skipped devices and reasons. Missing discard or flush counters produce null. A sample with no usable rates exits 1. Read and write latency, busy time and average queue depth are estimates. Summing multiple layers can count the same operation more than once. Guest metrics describe the virtual storage exposed by the hypervisor.

## Snapshot workflow

```bash
python3 main.py snapshot before.json
python3 main.py compare before.json
python3 main.py snapshot after.json
python3 main.py compare before.json after.json --json
```

One filename compares against the live system. Two filenames enable offline comparison. Schema 1 snapshots from 0.2.0 remain readable. Comparison tracks MD level, member count, state, degradation and sync action along with geometry, mounts, queue and identity fields. Transient mount IDs and sync progress are ignored. Compare returns zero on a successful comparison even when changes exist. Inspect the changes array for drift.

Snapshots can include serial numbers, hostnames, volume names and mount paths. Review them before sharing.

## Interpreting results

The tree identifies LVM and LUKS mappings from device-mapper UUID prefixes. Geometry extracts the active scheduler. Physical alignment checks use the parent disk's exposed physical block size and alignment offset when available. The separate 1 MiB boundary check is informational. Unknown capacity and a measured zero size have distinct findings.

## Tests

```bash
python3 -m unittest -v
```

The tests build a temporary sysfs and procfs layout with simulated devices. They require no root access or changes to real storage.

Licensed under GPL-3.0-only. See LICENSE.
