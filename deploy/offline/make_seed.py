"""Build one Debian NoCloud seed on the preparation machine."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["compile", "eval", "special"])
    parser.add_argument("index", type=int, choices=range(1, 255), metavar="1..254")
    parser.add_argument("--slots", type=int, required=True)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--env", type=Path, required=True, help="node credentials and private service URLs")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix(args.output.suffix + ".json").exists():
        parser.error("output ISO or manifest already exists")
    if not 1 <= args.slots <= 1024:
        parser.error("slots must be positive")
    subnet = {"compile": 1, "eval": 2, "special": 3}[args.role]
    node = f"{args.role}-{args.index:02d}"
    mac = f"52:54:00:77:{subnet:02x}:{args.index:02x}"
    address = f"10.77.{subnet}.{args.index}/16"
    config = {
        "node_id": node,
        "role": args.role,
        "native_socket": f"/run/algoos/{node}.sock",
        "work_root": f"/var/lib/algoos/{args.role}/{node}",
        "cache_root": f"/var/cache/algoos/{node}",
        "cache_max_bytes": 4 << 30,
        "max_parallel": args.slots,
    }
    user = {
        "hostname": node,
        "manage_etc_hosts": True,
        "package_update": False,
        "package_upgrade": False,
        "write_files": [
            {
                "path": "/etc/algoos/algoos.env",
                "permissions": "0640",
                "owner": "root:algoos",
                "encoding": "b64",
                "content": base64.b64encode(args.env.read_bytes()).decode("ascii"),
            },
            {
                "path": f"/etc/algoos/nodes/{node}.json",
                "permissions": "0640",
                "owner": "root:algoos",
                "content": json.dumps(config),
            },
            {"path": "/etc/algoos/node-slots.env", "content": f"ALGOOS_WORKERS={args.slots}\n"},
        ],
        "runcmd": [["bash", "/opt/algoos/deploy/scripts/install_node.sh"]],
    }
    network = {
        "version": 2,
        "ethernets": {
            "lab": {
                "match": {"macaddress": mac},
                "dhcp4": False,
                "dhcp6": False,
                "accept-ra": False,
                "addresses": [address],
            }
        },
    }
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "user-data").write_text("#cloud-config\n" + yaml.safe_dump(user))
        (root / "meta-data").write_text(yaml.safe_dump({"instance-id": args.instance_id, "local-hostname": node}))
        (root / "network-config").write_text(yaml.safe_dump(network))
        seed = root / "seed.iso"
        subprocess.run(
            [
                "xorriso",
                "-as",
                "mkisofs",
                "-quiet",
                "-volid",
                "CIDATA",
                "-joliet",
                "-rock",
                "-output",
                str(seed),
                "meta-data",
                "user-data",
                "network-config",
            ],
            cwd=root,
            check=True,
        )
        with open(args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            payload = seed.read_bytes()
            out.write(payload)
        manifest = {
            "node_id": node,
            "role": args.role,
            "instance_id": args.instance_id,
            "slots": args.slots,
            "mac": mac,
            "address": address,
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        with args.output.with_suffix(args.output.suffix + ".json").open("x") as out:
            json.dump(manifest, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
