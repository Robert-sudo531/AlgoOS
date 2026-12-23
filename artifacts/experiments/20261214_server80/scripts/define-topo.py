"""Unified KVM topology definer for A8, D8, 4-VM scale, and H8 on the 80-vCPU host."""
import argparse
import json
import pathlib
import subprocess

ROOT = pathlib.Path("/var/lib/libvirt/images/algoos80")
HOME = pathlib.Path("/root/algoos80")
BASE = ROOT / "initial.qcow2"

# Host CPU map:
# 0-3,40-43: host (8 vCPU, NUMA 0)
# 4-5,44-45: a80-load (4 vCPU, NUMA 0)
# 6-7,46-47: control (4 vCPU, NUMA 0)
# 8-11,48-51: data (8 vCPU, NUMA 0)
# 6-11,46-51: domserver (12 vCPU, NUMA 0)
# 12-39,52-79: execution pool (56 vCPU: 16 on NUMA 0, 40 on NUMA 1)

EXEC56_PAIRED = [c for p in range(12, 40) for c in (p, p + 40)]

A8_D8_CPUS = [EXEC56_PAIRED[i * 7 : (i + 1) * 7] for i in range(8)]

H8_CPUS = [
    [*range(20, 27), *range(60, 67)],  # 14 vCPU, NUMA 1
    [*range(27, 34), *range(67, 74)],  # 14 vCPU, NUMA 1
    [*range(12, 16), *range(52, 56)],  # 8 vCPU, NUMA 0
    [*range(16, 20), *range(56, 60)],  # 8 vCPU, NUMA 0
    [34, 74, 35],                      # 3 vCPU, NUMA 1
    [75, 36, 76],                      # 3 vCPU, NUMA 1
    [37, 77, 38],                      # 3 vCPU, NUMA 1
    [78, 39, 79],                      # 3 vCPU, NUMA 1
]

SCALE4_CPUS = [
    [*range(12, 19), *range(52, 59)],             # 14 vCPU, NUMA 0
    [19, 59, *range(20, 26), *range(60, 66)],     # 14 vCPU
    [*range(26, 33), *range(66, 73)],             # 14 vCPU, NUMA 1
    [*range(33, 40), *range(73, 80)],             # 14 vCPU, NUMA 1
]


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def define_vm(out: pathlib.Path, domain: str, suffix: int, mac_group: int, bridge: str, cpus: list[int], mem_gib: int, data_gb: int = 0):
    data = out / domain
    data.mkdir(parents=True)
    mac = f"52:54:00:80:{mac_group:02x}:{suffix:02x}"
    (data / "meta-data").write_text(f"instance-id: {domain}-r1\nlocal-hostname: {domain}\n")
    (data / "user-data").write_text("#cloud-config\ndisable_root: false\nssh_pwauth: false\n")
    (data / "network-config").write_text(
        "version: 2\nethernets:\n  lab:\n"
        f"    match: {{macaddress: '{mac}'}}\n    set-name: lab0\n"
        f"    addresses: [10.77.0.{suffix}/16]\n    dhcp4: false\n    dhcp6: false\n"
    )
    seed = ROOT / f"{domain}-seed.iso"
    run("cloud-localds", "-N", str(data / "network-config"), str(seed), str(data / "user-data"), str(data / "meta-data"))
    seed.chmod(0o644)
    disk = ROOT / f"{domain}.qcow2"
    run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", str(BASE), str(disk), "48G")
    args = []
    if data_gb > 0:
        extra = ROOT / f"{domain}-data.qcow2"
        run("qemu-img", "create", "-f", "qcow2", str(extra), f"{data_gb}G")
        args += ["--disk", f"path={extra},format=qcow2,bus=virtio"]
    xml = run(
        "virt-install", "--name", domain, "--memory", str(mem_gib * 1024),
        "--vcpus", f"{len(cpus)},cpuset={','.join(map(str, cpus))}",
        "--cpu", "host-passthrough", "--osinfo", "debian13", "--machine", "q35", "--boot", "uefi",
        "--disk", f"path={disk},format=qcow2,bus=virtio",
        "--disk", f"path={seed},device=cdrom,readonly=on",
        *args, "--network", f"bridge=br80-{bridge},model=virtio,mac={mac}",
        "--serial", f"file,path={ROOT}/{domain}-serial.log", "--graphics", "none",
        "--import", "--print-xml", "--dry-run",
    )
    (data / "domain.xml").write_text(xml)
    run("virsh", "define", str(data / "domain.xml"))
    for vcpu, cpu in enumerate(cpus):
        run("virsh", "vcpupin", domain, str(vcpu), str(cpu), "--config")
    run("virsh", "emulatorpin", domain, "0-3,40-43", "--config")
    (data / "domain.xml").write_text(run("virsh", "dumpxml", domain) + "\n")
    print(json.dumps({"domain": domain, "cpus": cpus, "memory_gib": mem_gib, "ip": f"10.77.0.{suffix}", "data_gb": data_gb}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("topo", choices=["a8", "d8", "scale4", "h8"])
    ap.add_argument("--scale-vcpu", type=int, default=14, help="vCPU per exec VM for scale4 (2,4,8,14)")
    args = ap.parse_args()

    assert run("virsh", "domstate", "a80-initial") == "shut off"
    running = set(run("virsh", "list", "--name").splitlines())
    assert running <= {"a80-load"}, f"other VMs still running: {running}"
    avail_kib = int(pathlib.Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    assert avail_kib > 170 * 1024**2, f"low MemAvailable: {avail_kib}"

    tag = f"{args.topo}-{args.scale_vcpu}" if args.topo == "scale4" else args.topo
    out = HOME / f"topo-{tag}"
    if out.exists():
        import shutil
        shutil.rmtree(out)
    out.mkdir()

    if args.topo == "a8":
        define_vm(out, "a80-a8-control", 10, 0x10, "svc", [6, 7, 46, 47], 12, 0)
        define_vm(out, "a80-a8-data", 20, 0x10, "svc", [8, 9, 10, 11, 48, 49, 50, 51], 28, 60)
        for i in range(8):
            define_vm(out, f"a80-a8-exec{i+1:02d}", 51 + i, 0x10, "exec", A8_D8_CPUS[i], 16, 0)
    elif args.topo == "d8":
        define_vm(out, "a80-d8-domserver", 21, 0x20, "svc", [*range(6, 12), *range(46, 52)], 40, 60)
        for i in range(8):
            define_vm(out, f"a80-d8-judge{i+1:02d}", 61 + i, 0x20, "exec", A8_D8_CPUS[i], 16, 24)
    elif args.topo == "scale4":
        v = args.scale_vcpu
        assert v in {2, 4, 8, 14}
        define_vm(out, "a80-s4-control", 10, 0x30, "svc", [6, 7, 46, 47], 12, 0)
        define_vm(out, "a80-s4-data", 20, 0x30, "svc", [8, 9, 10, 11, 48, 49, 50, 51], 28, 40)
        for i in range(4):
            # Take paired SMT siblings for the requested vCPU count (v is always even: 2,4,8,14)
            paired = []
            half = len(SCALE4_CPUS[i]) // 2
            # SCALE4_CPUS[i] for i=0,2,3 is [p0..p6, s0..s6]; for i=1 is [19,59,20..25,60..65]
            if i == 1:
                pairs = [(19, 59)] + [(20 + k, 60 + k) for k in range(6)]
            else:
                pairs = [(SCALE4_CPUS[i][k], SCALE4_CPUS[i][k + half]) for k in range(half)]
            cpus = [c for p in pairs[: v // 2] for c in p]
            define_vm(out, f"a80-s4-exec{i+1:02d}", 51 + i, 0x30, "exec", cpus, 32, 0)
    elif args.topo == "h8":
        define_vm(out, "a80-h8-control", 10, 0x40, "svc", [6, 7, 46, 47], 12, 0)
        define_vm(out, "a80-h8-data", 20, 0x40, "svc", [8, 9, 10, 11, 48, 49, 50, 51], 28, 60)
        for i in range(8):
            define_vm(out, f"a80-h8-exec{i+1:02d}", 51 + i, 0x40, "exec", H8_CPUS[i], 16, 0)


if __name__ == "__main__":
    main()
