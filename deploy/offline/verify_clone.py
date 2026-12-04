"""Read-only checks used by the host-side KVM clone orchestration."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node")
    parser.add_argument("mac")
    parser.add_argument("address")
    parser.add_argument("seed", type=Path)
    parser.add_argument("disk", type=Path)
    parser.add_argument("--domain-xml", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(args.seed.with_suffix(args.seed.suffix + ".json").read_text())
    if (manifest["node_id"], manifest["mac"], manifest["address"]) != (args.node, args.mac, args.address):
        raise ValueError("seed identity does not match requested node")
    if hashlib.sha256(args.seed.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError("seed ISO hash mismatch")
    if args.domain_xml:
        domain = ET.fromstring(sys.stdin.read())
        interfaces = domain.findall("devices/interface")
        disks = domain.findall("devices/disk[@device='disk']/source")
        if domain.findtext("name") != args.node or len(interfaces) != 1 or len(disks) != 1:
            raise ValueError("existing domain topology differs")
        interface = interfaces[0]
        if (
            interface.find("mac").get("address") != args.mac
            or interface.find("source").get("network") != "algoos-lab"
            or Path(disks[0].get("file")).resolve() != args.disk.resolve()
        ):
            raise ValueError("existing domain network or disk differs")
        if domain.findtext("vcpu") != str(manifest["slots"]):
            raise ValueError("existing domain vCPU count differs from seed slots")
    print(manifest["slots"])


if __name__ == "__main__":
    main()
