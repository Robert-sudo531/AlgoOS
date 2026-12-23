"""Define fresh A1 qcow2 overlays and static addresses from the shut-off Debian template."""
import json
import pathlib
import subprocess

root = pathlib.Path("/var/lib/libvirt/images/algoos80")
home = pathlib.Path("/root/algoos80")
base = root / "initial.qcow2"
out = home / "a1"
spec = (
    ("control", 10, "svc", range(6, 8), 12),
    ("data", 20, "svc", range(8, 12), 28),
    ("load", 30, "svc", range(4, 6), 8),
    ("exec", 51, "exec", range(12, 40), 128),
)

def run(*args):
    return subprocess.check_output(args, text=True).strip()

assert run("virsh", "domstate", "a80-initial") == "shut off"
assert not run("virsh", "list", "--name")
assert int(pathlib.Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]) > 181 * 1024**2
out.mkdir()
for name, suffix, bridge, cores, memory in spec:
    domain = "a80-" + name
    data = out / name
    data.mkdir()
    cpus = [*cores, *(x + 40 for x in cores)]
    mac = f"52:54:00:80:01:{suffix:02x}"
    (data / "meta-data").write_text(f"instance-id: {domain}-main-01\nlocal-hostname: {domain}\n")
    (data / "user-data").write_text("#cloud-config\ndisable_root: false\nssh_pwauth: false\n")
    (data / "network-config").write_text(
        "version: 2\nethernets:\n  lab:\n"
        f"    match: {{macaddress: '{mac}'}}\n    set-name: lab0\n"
        f"    addresses: [10.77.0.{suffix}/16]\n    dhcp4: false\n    dhcp6: false\n"
    )
    seed = root / f"{domain}-seed.iso"
    run("cloud-localds", "-N", str(data/"network-config"), str(seed), str(data/"user-data"), str(data/"meta-data"))
    seed.chmod(0o644)
    disk = root / (domain + ".qcow2")
    run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base), str(disk), "48G")
    args = []
    if name in {"data", "load"}:
        extra = root / f"{domain}-data.qcow2"
        run("qemu-img", "create", "-f", "qcow2", str(extra), "100G" if name == "data" else "44G")
        args += ["--disk", f"path={extra},format=qcow2,bus=virtio"]
    xml = run(
        "virt-install", "--name", domain, "--memory", str(memory * 1024),
        "--vcpus", f"{len(cpus)},cpuset={','.join(map(str,cpus))}",
        "--cpu", "host-passthrough", "--osinfo", "debian13", "--machine", "q35", "--boot", "uefi",
        "--disk", f"path={disk},format=qcow2,bus=virtio",
        "--disk", f"path={seed},device=cdrom,readonly=on",
        *args, "--network", f"bridge=br80-{bridge},model=virtio,mac={mac}",
        "--serial", f"file,path={root}/{domain}-serial.log", "--graphics", "none",
        "--import", "--print-xml", "--dry-run",
    )
    (data / "domain.xml").write_text(xml)
    run("virsh", "define", str(data/"domain.xml"))
    for vcpu, cpu in enumerate(cpus):
        run("virsh", "vcpupin", domain, str(vcpu), str(cpu), "--config")
    run("virsh", "emulatorpin", domain, "0-3,40-43", "--config")
    (data / "domain.xml").write_text(run("virsh", "dumpxml", domain) + "\n")
    print(json.dumps({"domain": domain, "cpus": cpus, "memory_gib": memory, "address": suffix}), flush=True)
