# IPv6 Dual-Stack Lab

An offline command-line lab for reasoning about two separate paths to the
same service. A working IPv4 address does not explain a failed IPv6 path,
and an AAAA record does not prove that a client can reach the service.

## Run

Requires Python 3.10 or newer, no extra packages or administrator access.
From this directory:

```sh
python dual_stack.py office.example.json
python -m unittest discover -v
```

The sample compares six expectations:

| Name | IPv4 | IPv6 |
| --- | --- | --- |
| portal | reaches the services LAN through the router | also reaches the services LAN through the router |
| printer | stays on the desk LAN | no AAAA record |
| inventory | reaches the services LAN through the router | AAAA exists, but the server has no IPv6 return gateway |

A PASS means the model matched the stated expectation, including intentional
failures. Exit 0 means all expectations match, 1 means at least one mismatch,
and 2 means the fixture could not be read or validated.

## What you supply

- **LANs**: distinct CIDR prefixes, keyed by `ipv4` or `ipv6`. One prefix per
  family on each LAN; overlapping prefixes are rejected.
- **Hosts**: interfaces with a LAN, address/CIDR, and an optional gateway.
  The interface's prefix must match its LAN. A configured gateway must be
  the same family, on that LAN, and owned by a host marked `"routing": true`.
- **DNS**: a synthetic name pinned to a declared host, with one A and/or
  AAAA answer. The address must belong to that host.
- **Probes**: explicitly named source host and LAN, target DNS name, and a
  boolean expectation for each family. The model checks the outbound and
  return legs separately.

## Practice: fix only the broken family

1. Copy the sample JSON and run it. Find the inventory probe and explain why
   adding an AAAA record cannot fix it.
2. On inventory's IPv6 interface only, add `"gateway": "2001:db8:2::1"`.
   Run again without changing expectations: exactly one check should now fail,
   because the modeled path is reachable where the old fixture expected failure.
3. Set inventory's IPv6 expectation to true and run once more. Then try the
   desk-side router address instead: validation should report an off-link
   gateway before attempting any probe.

This is a narrow model: same LAN or one directly attached router per leg.
It uses explicit in-prefix gateways; it does not model IPv6 link-local
scope, router advertisements, route selection, firewalls, packet loss, or DNS
lookups. It reads a local fixture only: no packets, discovery, OS configuration,
or cloud resources. Do not interpret a modeled path as actual connectivity.
