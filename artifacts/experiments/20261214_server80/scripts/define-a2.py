"""Define fresh A2 qcow2 overlays and static addresses from the shut-off Debian template."""
import json
import pathlib
import subprocess

root = pathlib.Path("/var/lib/libvirt/images/algoos80")
home = pathlib.Path("/root/algoos80")
base = root / "initial.qcow2"
out = home / "a2"

# A2: control (4/12), data (8/28), load (4/8 running), 2x exec (28/64 each)
spec = (
    ("a2-control", 10, "svc", range(6, 8), 12, 0),
    ("a2-data", 20, "svc", range(8, 12), 28, 100),
    ("a2-exec01", 51, "exec", range(12, 26), 64, 0),
    ("a2-exec02", 52, "exec", range(26, 40), 64, 0),
)


def run(*args):
    return subprocess.check_output(args, text=True).strip()


assert run("virsh", "domstate", "a80-initial") == "shut off"
running = set(run("virsh", "list", "--name").splitlines())
assert running <= {"a80-load"}, f"unexpected running VMs before defining A2: {running}"
avail_kib = int(pathlib.Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
assert avail_kib > 172 * 1024**2, f"unexpectedly low MemAvailable: {avail_kib} KiB"

out.mkdir(exist_ok=False)
for name, suffix, bridge, cores, memory, data_gb in spec:
    domain = "a80-" + name
    data = out / name
    data.mkdir()
    cpus = [*cores, *(x + 40 for x in cores)]
    mac = f"52:54:00:80:03:{suffix:02x}"
    (data / "meta-data").write_text(f"instance-id: {domain}-main-01\nlocal-hostname: {domain}\n")
    (data / "user-data").write_text("#cloud-config\ndisable_root: false\nssh_pwauth: false\n")
    (data / "network-config").write_text(
        "version: 2\nethernets:\n  lab:\n"
        f"    match: {{macaddress: '{mac}'}}\n    set-name: lab0\n"
        f"    addresses: [10.77.0.{suffix}/16]\n    dhcp4: false\n    dhcp6: false\n"
    )
    seed = root / f"{domain}-seed.iso"
    run("cloud-localds", "-N", str(data / "network-config"), str(seed), str(data / "user-data"), str(data / "meta-data"))
    seed.chmod(0o644)
    disk = root / (domain + ".qcow2")
    run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base), str(disk), "48G")
    args = []
    if data_gb > 0:
        extra = root / f"{domain}-data.qcow2"
        run("qemu-img", "create", "-f", "qcow2", str(extra), f"{data_gb}G")
        args += ["--disk", f"path={extra},format=qcow2,bus=virtio"]
    xml = run(
        "virt-install", "--name", domain, "--memory", str(memory * 1024),
        "--vcpus", f"{len(cpus)},cpuset={','.join(map(str, cpus))}",
        "--cpu", "host-passthrough", "--osinfo", "debian13", "--machine", "q35", "--boot", "uefi",
        "--disk", f"path={disk},format=qcow2,bus=virtio",
        "--disk", f"path={seed},device=cdrom,readonly=on",
        *args, "--network", f"bridge=br80-{bridge},model=virtio,mac={mac}",
        "--serial", f"file,path={root}/{domain}-serial.log", "--graphics", "none",
        "--import", "--print-xml", "--dry-run",
    )
    (data / "domain.xml").write_text(xml)
    run("virsh", "define", str(data / "domain.xml"))
    for vcpu, cpu in enumerate(cpus):
        run("virsh", "vcpupin", domain, str(vcpu), str(cpu), "--config")
    run("virsh", "emulatorpin", domain, "0-3,40-43", "--config")
    (data / "domain.xml").write_text(run("virsh", "dumpxml", domain) + "\n")
    print(json.dumps({"domain": domain, "cpus": cpus, "memory_gib": memory, "address": suffix}), flush=True)
