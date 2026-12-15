"""Validate and exercise a declared dual-stack topology without using the network."""
import argparse
from dataclasses import dataclass
from ipaddress import IPv4Interface, IPv6Interface, ip_address, ip_interface, ip_network
import json
from pathlib import Path
import sys


class InvalidLab(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise InvalidLab(message)


def mapping(value, where):
    require(isinstance(value, dict), f"{where}: expected an object")
    return value


def read_address(parser, value, where):
    require(isinstance(value, str), f"{where}: expected a string")
    try:
        return parser(value)
    except ValueError as exc:
        raise InvalidLab(f"{where}: {exc}") from exc


@dataclass(frozen=True)
class Port:
    host: str
    lan: str
    interface: IPv4Interface | IPv6Interface


class Lab:
    def __init__(self, spec):
        mapping(spec, "fixture")
        self.lans = {}
        self.ports = {}
        self.hosts = {}
        self.by_address = {}
        self.gateways = {}
        self.dns = {}
        self.parse_networks(mapping(spec.get("lans"), "lans"))
        self.parse_hosts(mapping(spec.get("hosts"), "hosts"))
        self.parse_dns(mapping(spec.get("dns"), "dns"))
        self.probes = self.parse_probes(spec.get("probes"))

    def parse_networks(self, lans):
        require(lans, "lans: define at least one LAN")
        for name, families in lans.items():
            require(name, "lans: names cannot be empty")
            self.lans[name] = {}
            require(mapping(families, f"LAN {name}"), f"LAN {name}: missing prefixes")
            for key, prefix in families.items():
                where = f"LAN {name} {key}"
                require(key in {"ipv4", "ipv6"}, f"{where}: unknown family")
                network = read_address(ip_network, prefix, where)
                require(key == f"ipv{network.version}", f"{where}: CIDR family mismatch")
                for other_name, other in self.lans.items():
                    if key in other:
                        require(not network.overlaps(other[key]),
                                f"{where}: overlaps LAN {other_name} {key}")
                self.lans[name][key] = network

    def parse_hosts(self, hosts):
        require(hosts, "hosts: define at least one host")
        for host, data in hosts.items():
            require(host, "hosts: names cannot be empty")
            data = mapping(data, f"host {host}")
            routing = data.get("routing", False)
            require(type(routing) is bool, f"host {host}: routing must be a boolean")
            self.hosts[host] = routing
            interfaces = data.get("interfaces")
            require(isinstance(interfaces, list) and interfaces, f"host {host}: missing interfaces")
            for item in interfaces:
                item = mapping(item, f"host {host} interface")
                lan = item.get("lan")
                require(isinstance(lan, str) and lan in self.lans, f"host {host}: unknown LAN")
                where = f"host {host} on {lan}"
                raw = item.get("address")
                require(isinstance(raw, str) and "/" in raw, f"{where}: address needs a CIDR suffix")
                addr = read_address(ip_interface, raw, where)
                require(not isinstance(addr, IPv6Interface) or addr.scope_id is None,
                        f"{where}: scoped IPv6 addresses are outside this model")
                key = f"ipv{addr.version}"
                network = self.lans[lan].get(key)
                require(network == addr.network, f"{where}: interface prefix does not match LAN {key}")
                require(not (addr.version == 4 and network.prefixlen < 31 and
                             addr.ip in {network.network_address, network.broadcast_address}),
                        f"{where}: IPv4 network/broadcast address is not a host")
                require(addr.ip not in self.by_address, f"{where}: duplicate address {addr.ip}")
                slot = (host, lan, addr.version)
                require(slot not in self.ports, f"{where}: only one interface per family per LAN")
                port = Port(host, lan, addr)
                self.ports[slot] = self.by_address[addr.ip] = port
                if "gateway" in item:
                    gateway = read_address(ip_address, item["gateway"], f"{where} gateway")
                    require(gateway.version == addr.version, f"{where}: gateway family mismatch")
                    require(gateway in network and gateway != addr.ip,
                            f"{where}: gateway must be on-link and not the host itself")
                    self.gateways[slot] = gateway
        for slot, gateway in self.gateways.items():
            host, lan, _ = slot
            other = self.by_address.get(gateway)
            require(other is not None and other.lan == lan and self.hosts[other.host],
                    f"host {host} on {lan}: gateway must be a declared routing interface")

    def parse_dns(self, dns):
        for name, record in dns.items():
            require(name and name == name.lower() and not name.endswith("."),
                    f"DNS {name!r}: use lowercase names without a trailing dot")
            record = mapping(record, f"DNS {name}")
            owner = record.get("host")
            require(isinstance(owner, str) and owner in self.hosts, f"DNS {name}: unknown host")
            require(not (set(record) - {"host", "A", "AAAA"}), f"DNS {name}: use A or AAAA")
            require("A" in record or "AAAA" in record, f"DNS {name}: missing records")
            answers = {}
            for rr, family in (("A", 4), ("AAAA", 6)):
                if rr not in record:
                    continue
                address = read_address(ip_address, record[rr], f"DNS {name} {rr}")
                require(address.version == family, f"DNS {name} {rr}: address family mismatch")
                port = self.by_address.get(address)
                require(port is not None and port.host == owner,
                        f"DNS {name} {rr}: address not assigned to {owner}")
                answers[family] = port
            self.dns[name] = answers

    def parse_probes(self, probes):
        require(isinstance(probes, list) and probes, "probes: define at least one paired probe")
        result = []
        for index, item in enumerate(probes, 1):
            where = f"probe {index}"
            item = mapping(item, where)
            source, lan, target = (item.get(field) for field in ("source", "lan", "target"))
            require(isinstance(source, str) and source in self.hosts, f"{where}: unknown source")
            require(isinstance(lan, str) and any((source, lan, v) in self.ports for v in (4, 6)),
                    f"{where}: source is not attached to the declared LAN")
            require(isinstance(target, str) and target in self.dns, f"{where}: unknown DNS name")
            expected = mapping(item.get("expect"), where + " expect")
            require(set(expected) == {"ipv4", "ipv6"} and all(type(v) is bool for v in expected.values()),
                    f"{where}: expect needs both ipv4 and ipv6 booleans")
            result.append((source, lan, target, expected))
        return result

    def leg(self, source, dest, family):
        if source.lan == dest.lan:
            return True, f"same LAN {source.lan}"
        gateway = self.gateways.get((source.host, source.lan, family))
        if gateway is None:
            return False, f"{source.host} has no gateway on {source.lan}"
        router = self.by_address[gateway].host
        if (router, dest.lan, family) not in self.ports:
            return False, f"{router} has no IPv{family} port on {dest.lan}"
        return True, f"via {router}"

    def check(self, host, lan, name, family):
        dest = self.dns[name].get(family)
        source = self.ports.get((host, lan, family))
        if dest is None:
            return False, "DNS has no " + ("A" if family == 4 else "AAAA") + " record"
        if source is None:
            return False, f"{host} has no IPv{family} interface on {lan}"
        ok, forward = self.leg(source, dest, family)
        if not ok:
            return False, f"outbound: {forward}"
        ok, reverse = self.leg(dest, source, family)
        if not ok:
            return False, f"return: {reverse}"
        return True, f"{dest.interface.ip} ({forward}; return {reverse})"

    def report(self):
        results = []
        for host, lan, name, expected in self.probes:
            for family in (4, 6):
                actual, reason = self.check(host, lan, name, family)
                want = expected[f"ipv{family}"]
                results.append((host, lan, name, family, want, actual, reason))
        return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args(argv)
    try:
        model = Lab(json.loads(args.fixture.read_text(encoding="utf-8")))
    except (OSError, UnicodeError, json.JSONDecodeError, InvalidLab) as exc:
        print(f"Invalid lab: {exc}", file=sys.stderr)
        return 2
    results = model.report()
    passed = 0
    for host, lan, name, family, expected, actual, reason in results:
        passed += expected == actual
        status = "PASS" if expected == actual else "FAIL"
        expected_label = "reachable" if expected else "unreachable"
        actual_label = "reachable" if actual else "unreachable"
        print(f"{status} {host}@{lan} -> {name} IPv{family}: "
              f"expected {expected_label}, got {actual_label}; {reason}")
    print(f"{passed}/{len(results)} reachability expectations matched")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
