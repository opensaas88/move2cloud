"""Tests de la préparation de l'invité par virt-v2v (décision, exécution, intégration pipeline)."""

import os
import stat
import sys
import textwrap

import pytest

import app.services.conversion_service as cs
from app.config import settings
from app.models.schemas import (
    CheckLevel,
    CompatibilityReport,
    DiskBus,
    FirmwareType,
    GuestPreparation,
    OSType,
    SourceFormat,
    TaskStatus,
)
from app.services import guest_preparation as gp

READY = gp.V2vCapabilities(available=True, version="2.4.0", block_driver_option=True,
                           virtio_win="/usr/share/virtio-win/virtio-win.iso", firstboot_tool=True, kvm=True)
NO_V2V = gp.V2vCapabilities()
NO_VIRTIO = gp.V2vCapabilities(available=True, version="2.2.0", firstboot_tool=True)


def _codes(report, level=None):
    return [c.code for c in report.checks if level is None or c.level == level]


# ── Décision ──────────────────────────────────

@pytest.mark.parametrize("requested, os_type, caps, expected, codes", [
    (GuestPreparation.AUTO, OSType.WINDOWS, READY, True, []),
    (GuestPreparation.AUTO, OSType.LINUX, READY, False, []),
    (GuestPreparation.AUTO, OSType.WINDOWS, NO_VIRTIO, False, [("v2v.unavailable", CheckLevel.WARNING)]),
    (GuestPreparation.VIRT_V2V, OSType.LINUX, NO_VIRTIO, True, []),
    (GuestPreparation.VIRT_V2V, OSType.WINDOWS, NO_VIRTIO, False, [("v2v.unavailable", CheckLevel.ERROR)]),
    (GuestPreparation.VIRT_V2V, OSType.LINUX, NO_V2V, False, [("v2v.unavailable", CheckLevel.ERROR)]),
    (GuestPreparation.NONE, OSType.WINDOWS, READY, False, []),
])
def test_plan_preparation(requested, os_type, caps, expected, codes):
    report = CompatibilityReport()
    assert gp.plan_preparation(requested, os_type, caps, report) is expected
    assert [(c.code, c.level) for c in report.checks] == codes


def test_missing_dependencies_are_named():
    missing = NO_VIRTIO.missing_for(OSType.WINDOWS)
    assert len(missing) == 1 and "virtio-win" in missing[0]
    assert NO_V2V.missing_for(OSType.LINUX)[0].startswith("virt-v2v")
    assert READY.as_dict()["windows_ready"] is True


@pytest.fixture
def windows_tools(tmp_path, monkeypatch):
    """Dossiers virtio-win et virt-tools vides, comme dans l'image Docker sans volume rempli."""
    drivers, tools = tmp_path / "virtio-win", tmp_path / "virt-tools"
    drivers.mkdir()
    tools.mkdir()
    monkeypatch.setattr(settings, "virtio_win", str(drivers))
    monkeypatch.setattr(settings, "virt_tools_dir", str(tools))
    monkeypatch.setattr(gp, "_probe_binary", lambda: gp.V2vCapabilities(available=True, version="2.4.0"))
    return drivers, tools


def test_capabilities_without_binary(monkeypatch):
    monkeypatch.setattr(settings, "virt_v2v_binary", "virt-v2v-absent-xyz")
    gp._probe_binary.cache_clear()
    try:
        assert gp.capabilities().available is False
    finally:
        gp._probe_binary.cache_clear()


def test_empty_driver_directory_is_not_ready(windows_tools):
    drivers, tools = windows_tools
    (tools / "rhsrvany.exe").touch()
    (drivers / "virtio-win.iso.part").write_bytes(b"x")  # téléchargement interrompu
    caps = gp.capabilities()
    assert caps.virtio_win is None and caps.windows_ready is False


def test_drivers_added_later_are_seen_without_restart(windows_tools):
    drivers, tools = windows_tools
    assert gp.capabilities().windows_ready is False
    (drivers / "vioscsi" / "2k22").mkdir(parents=True)
    (drivers / "vioscsi" / "2k22" / "vioscsi.inf").touch()
    (tools / "rhsrvany.exe").touch()
    assert gp.capabilities().windows_ready is True


def test_empty_iso_is_ignored(tmp_path, monkeypatch):
    iso = tmp_path / "virtio-win.iso"
    monkeypatch.setattr(settings, "virtio_win", str(iso))
    iso.touch()
    assert gp._resolve_virtio_win() is None
    iso.write_bytes(b"CD001")
    assert gp._resolve_virtio_win() == str(iso)


# ── Commande & analyse des sorties ────────────

def test_build_command():
    cmd = gp.build_v2v_command("/w/src.vmdk", SourceFormat.VMDK, "/w/out", "guest", "virtio-scsi", READY)
    assert cmd[1:6] == ["-i", "disk", "-if", "vmdk", "/w/src.vmdk"]
    assert ["--root", "single"] == cmd[cmd.index("--root"):cmd.index("--root") + 2]
    assert cmd[-2:] == ["--block-driver", "virtio-scsi"]
    # Version sans --block-driver : option omise
    assert "--block-driver" not in gp.build_v2v_command("/s", SourceFormat.RAW, "/o", "g", "virtio-scsi", NO_VIRTIO)


def test_parse_output():
    lines = textwrap.dedent("""\
        [   0.0] Setting up the source: -i disk /w/src.vmdk
        [  12.5] Inspecting the source
        [  40.1] Converting Windows Server 2016 Standard to run on KVM
        virt-v2v: warning: /usr/share/virt-tools/pnp_wait.exe is missing.
        Firstboot scripts may conflict with PnP.

        virt-v2v: This guest has virtio drivers installed.
        [ 120.0] Finishing off
    """).splitlines()
    log = gp.parse_v2v_output(lines)
    assert log.guest == "Windows Server 2016 Standard"
    assert log.warnings == ["/usr/share/virt-tools/pnp_wait.exe is missing. Firstboot scripts may conflict with PnP."]
    assert log.notes == ["This guest has virtio drivers installed."]
    assert log.error is None
    log = gp.parse_v2v_output(["virt-v2v: error: inspection could not detect the source guest", "(or physical machine)."])
    assert log.error == "inspection could not detect the source guest (or physical machine)."


def test_parse_output_real_virt_v2v_2_4_log():
    """Journal réel de virt-v2v 2.4.0 (conversion d'un Ubuntu 24.04 VMware)."""
    lines = textwrap.dedent("""        [   0.0] Setting up the source: -i disk /w/guest.vmdk
        [   1.0] Opening the source
        [  30.1] Inspecting the source
        [  45.9] Checking for sufficient free disk space in the guest
        [  45.9] Converting Ubuntu 24.04 LTS to run on KVM
        virt-v2v: warning: could not determine a way to update the configuration of Grub2
        virt-v2v: The QEMU Guest Agent will be installed for this guest at first boot.
        virt-v2v: This guest has virtio drivers installed.
        [ 168.0] Mapping filesystem data to avoid copying unused and blank areas
        [ 180.0] Finishing off
    """).splitlines()
    log = gp.parse_v2v_output(lines)
    assert log.guest == "Ubuntu 24.04 LTS"
    assert log.warnings == ["could not determine a way to update the configuration of Grub2"]
    assert log.notes == ["The QEMU Guest Agent will be installed for this guest at first boot.",
                         "This guest has virtio drivers installed."]


@pytest.mark.parametrize("xml, expected", [
    ("<domain><os><type>hvm</type></os><devices><disk device='disk'><target dev='sda' bus='scsi'/></disk>"
     "<interface><model type='virtio'/></interface></devices></domain>",
     (DiskBus.SCSI, FirmwareType.BIOS, "virtio")),
    ("<domain><os firmware='efi'/><devices><disk device='disk'><target dev='vda' bus='virtio'/></disk></devices></domain>",
     (DiskBus.VIRTIO, FirmwareType.UEFI, None)),
    ("<domain><os><loader readonly='yes'>/x/OVMF.fd</loader></os><devices><disk device='disk'>"
     "<target dev='hda' bus='ide'/></disk><interface><model type='rtl8139'/></interface></devices></domain>",
     (DiskBus.IDE, FirmwareType.UEFI, "rtl8139")),
    ("not xml", (None, None, None)),
])
def test_parse_domain(xml, expected):
    assert gp.parse_v2v_domain(xml) == expected


# ── Exécution avec un faux virt-v2v ───────────

FAKE_V2V = r'''#!{python}
"""Faux virt-v2v : imite les sorties de virt-v2v 2.x (mode -o local)."""
import os, shutil, sys
args = sys.argv[1:]
mode = os.environ.get("FAKE_V2V_MODE", "ok")
if args == ["--version"]:
    print("virt-v2v 2.4.0"); sys.exit(0)
if args == ["--help"]:
    print("  --block-driver <driver>   Prefer 'virtio-blk' or 'virtio-scsi'"); sys.exit(0)
src = args[args.index("-if") + 2]
out, name = args[args.index("-os") + 1], args[args.index("-on") + 1]
print("[   0.0] Setting up the source: -i disk " + src)
# virt-v2v crée des sockets UNIX dans TMPDIR : chemin limité à 108 octets.
if len(os.path.join(os.environ["TMPDIR"], "v2v.XXXXXX", "in0")) >= 108:
    print("virt-v2v: error: qemu-nbd did not start up (socket path too long)"); sys.exit(1)
with open(os.path.join(out, "tmpdir.txt"), "w") as fh:
    fh.write(os.environ["TMPDIR"])
print("[   1.0] Inspecting the source")
if mode == "fail":
    print("virt-v2v: error: inspection could not detect the source guest (or")
    print("physical machine).")
    sys.exit(1)
print("[   2.0] Converting Windows Server 2019 Standard to run on KVM")
if mode == "nodrivers":
    print("virt-v2v: warning: there are no virtio drivers available for this")
    print("version of Windows.")
    bus, nic = "ide", "rtl8139"
else:
    bus = "scsi" if "virtio-scsi" in args else "virtio"
    nic = "virtio"
print("[   3.0] Copying disk 1/1")
shutil.copyfile(src, os.path.join(out, name + "-sda"))
with open(os.path.join(out, name + ".xml"), "w") as fh:
    fh.write("<domain><os><type>hvm</type></os><devices><disk device='disk'>"
             "<target dev='sda' bus='%s'/></disk><interface><model type='%s'/></interface>"
             "</devices></domain>" % (bus, nic))
print("[   4.0] Finishing off")
'''


@pytest.fixture
def fake_v2v(tmp_path, monkeypatch):
    script = tmp_path / "virt-v2v"
    script.write_text(FAKE_V2V.replace("{python}", sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(settings, "virt_v2v_binary", str(script))
    return script


def _source(tmp_path):
    src = tmp_path / "src.raw"
    src.write_bytes(b"\x55" * 4096)
    return str(src)


def test_run_virt_v2v_success(tmp_path, fake_v2v):
    stages, report = [], CompatibilityReport()
    result = gp.run_virt_v2v(_source(tmp_path), SourceFormat.RAW, str(tmp_path / "out"), "guest",
                             DiskBus.SCSI, READY, report, stages.append)
    assert open(result.path, "rb").read() == b"\x55" * 4096
    assert result.guest == "Windows Server 2019 Standard"
    assert (result.disk_bus, result.firmware, result.nic_model) == (DiskBus.SCSI, FirmwareType.BIOS, "virtio")
    assert stages[0].startswith("Setting up the source") and "Finishing off" in stages
    assert "v2v.done" in _codes(report, CheckLevel.OK)
    assert report.errors == [] and report.warnings == []
    assert os.path.exists(tmp_path / "out" / "virt-v2v.log")
    # TMPDIR court, distinct du répertoire de travail, supprimé après exécution
    used_tmp = (tmp_path / "out" / "tmpdir.txt").read_text()
    assert not used_tmp.startswith(str(tmp_path)) and not os.path.exists(used_tmp)


def test_run_virt_v2v_without_drivers_reports_fallback(tmp_path, fake_v2v, monkeypatch):
    monkeypatch.setenv("FAKE_V2V_MODE", "nodrivers")
    report = CompatibilityReport()
    result = gp.run_virt_v2v(_source(tmp_path), SourceFormat.RAW, str(tmp_path / "o"), "guest",
                             DiskBus.SCSI, READY, report)
    assert result.disk_bus == DiskBus.IDE
    assert {"v2v.warning", "v2v.disk_bus", "v2v.nic"} <= set(_codes(report, CheckLevel.WARNING))


def test_switch_between_virtio_buses_is_informational(tmp_path, fake_v2v):
    """virt-v2v choisit virtio-blk alors que scsi était demandé : simple information."""
    report = CompatibilityReport()
    result = gp.run_virt_v2v(_source(tmp_path), SourceFormat.RAW, str(tmp_path / "o"), "guest",
                             DiskBus.SCSI, NO_VIRTIO, report)  # sans --block-driver → virtio-blk
    assert result.disk_bus == DiskBus.VIRTIO
    assert "v2v.disk_bus" in _codes(report, CheckLevel.INFO) and report.warnings == []


def test_run_virt_v2v_failure(tmp_path, fake_v2v, monkeypatch):
    monkeypatch.setenv("FAKE_V2V_MODE", "fail")
    report = CompatibilityReport()
    with pytest.raises(gp.GuestPreparationError, match="inspection"):
        gp.run_virt_v2v(_source(tmp_path), SourceFormat.RAW, str(tmp_path / "o"), "guest",
                        DiskBus.SCSI, READY, report)
    assert _codes(report, CheckLevel.ERROR) == ["v2v.failed"]


def test_run_virt_v2v_timeout(tmp_path, monkeypatch):
    script = tmp_path / "slow-v2v"
    script.write_text(f"#!{sys.executable}\nimport time\nprint('[   0.0] Setting up', flush=True)\ntime.sleep(30)\n")
    script.chmod(0o755)
    monkeypatch.setattr(settings, "virt_v2v_binary", str(script))
    monkeypatch.setattr(settings, "v2v_timeout_seconds", 1)
    with pytest.raises(gp.GuestPreparationError, match="délai"):
        gp.run_virt_v2v(_source(tmp_path), SourceFormat.RAW, str(tmp_path / "o"), "guest",
                        DiskBus.VIRTIO, READY, CompatibilityReport())


# ── Intégration pipeline ──────────────────────

@pytest.fixture
def _pipeline(monkeypatch, tmp_path, fake_v2v):
    """Pipeline avec S3/qemu/Glance simulés et vrai lanceur virt-v2v (faux binaire)."""
    from app.services import disk_inspection, glance_service, s3_service
    from tests.disk_images import mbr, vmdk_sparse_header

    data = vmdk_sparse_header(capacity_bytes=10 * 1024**3)
    calls = {"upload": None, "convert_src": None, "compare": None}

    def fake_convert(src, dst, fmt):
        calls["convert_src"] = (src, fmt)
        with open(dst, "wb") as fh:
            fh.write(b"QCOW2")
        return True

    monkeypatch.setattr(cs, "TEMP_DIR", str(tmp_path / "work"))
    monkeypatch.setattr(s3_service, "check_object_exists", lambda k, creds=None: {"ContentLength": len(data)})
    monkeypatch.setattr(s3_service, "read_object_head", lambda k, n, creds=None: data[:n])
    monkeypatch.setattr(s3_service, "download_from_s3",
                        lambda k, p, cb=None, creds=None, total_size=None: open(p, "wb").write(data))
    monkeypatch.setattr(disk_inspection, "inspect_with_qemu",
                        lambda p, f, r: setattr(r, "virtual_size_bytes", 10 * 1024**3))
    monkeypatch.setattr(cs, "_run_qemu_convert", fake_convert)
    monkeypatch.setattr(disk_inspection, "compare_images",
                        lambda s, f, d: calls.__setitem__("compare", (s, f)) or True)
    monkeypatch.setattr(disk_inspection, "check_converted_image", lambda p, e, r: e)
    monkeypatch.setattr(disk_inspection, "read_disk_head", lambda p: mbr([(0x07, 2048, 4096, True)]))
    monkeypatch.setattr(glance_service, "upload_to_glance", lambda **kw: calls.__setitem__("upload", kw) or "img")
    monkeypatch.setattr(gp, "capabilities", lambda: READY)
    return calls


async def _run(prep, os_type="windows"):
    task = cs.create_conversion_task(s3_key="vm/win.vmdk", image_name="win", os_type=os_type)
    await cs._execute_pipeline(task_id=task.task_id, s3_key="vm/win.vmdk", image_name="win",
                               os_type=os_type, guest_preparation=prep)
    return task


async def test_pipeline_prepares_windows_automatically(_pipeline, tmp_path):
    task = await _run("auto")
    try:
        assert task.status == TaskStatus.COMPLETED, task.error
        assert task.guest_preparation == "virt-v2v"
        # La conversion et la comparaison portent sur le disque préparé (QCOW2)
        assert _pipeline["convert_src"][0].endswith("v2v/guest-sda") and _pipeline["convert_src"][1] == "qcow2"
        assert _pipeline["compare"][1] == SourceFormat.QCOW2
        assert _pipeline["upload"]["disk_bus"] == "scsi"
        assert {"v2v.done", "v2v.compare"} <= set(_codes(task.compatibility))
        assert not os.path.exists(tmp_path / "work" / task.task_id)  # nettoyage
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_uses_bus_chosen_by_v2v(_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_V2V_MODE", "nodrivers")
    task = await _run("auto")
    try:
        assert task.status == TaskStatus.COMPLETED
        assert _pipeline["upload"]["disk_bus"] == "ide" and task.disk_bus == "ide"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_skips_preparation_for_linux_auto(_pipeline):
    task = await _run("auto", os_type="linux")
    try:
        assert task.status == TaskStatus.COMPLETED
        assert task.guest_preparation == "none"
        assert _pipeline["convert_src"][1] == "vmdk"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_fails_on_v2v_error_before_conversion(_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_V2V_MODE", "fail")
    task = await _run("virt-v2v")
    try:
        assert task.status == TaskStatus.FAILED
        assert _pipeline["convert_src"] is None
        assert task.compatibility.errors[0].code == "v2v.failed"
    finally:
        cs._tasks.pop(task.task_id, None)


async def test_pipeline_forced_without_dependencies_fails_before_download(_pipeline, monkeypatch):
    monkeypatch.setattr(gp, "capabilities", lambda: NO_VIRTIO)
    task = await _run("virt-v2v")
    try:
        assert task.status == TaskStatus.FAILED
        assert task.compatibility.errors[0].code == "v2v.unavailable"
        assert task.source_size_bytes is None  # rien téléchargé
    finally:
        cs._tasks.pop(task.task_id, None)


# ── API ───────────────────────────────────────

def test_capabilities_endpoint(client, monkeypatch):
    monkeypatch.setattr(gp, "capabilities", lambda: READY)
    body = client.get("/api/conversion/capabilities").json()
    assert body["virt_v2v"]["windows_ready"] is True and body["virt_v2v"]["version"] == "2.4.0"


def test_start_rejects_forced_v2v_when_unavailable(client, dummy_full_config, monkeypatch):
    monkeypatch.setattr(gp, "capabilities", lambda: NO_VIRTIO)
    res = client.post("/api/conversion/start", json={
        "s3_key": "a.vmdk", "image_name": "img", "os_type": "windows", "guest_preparation": "virt-v2v",
    })
    assert res.status_code == 400 and "virtio-win" in res.json()["detail"]
