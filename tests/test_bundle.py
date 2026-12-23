from __future__ import annotations

import hashlib
import json
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from minimal_agora.bundle import create_research_bundle, verify_research_bundle


def _make_run_dir(base: Path, name: str = "run_001") -> Path:
    run_dir = base / name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "brief.md").write_text("# Brief\nSummary of findings.\n", encoding="utf-8")
    (run_dir / "dashboard.html").write_text(
        "<html><body>Dashboard</body></html>\n", encoding="utf-8"
    )
    (run_dir / "report.json").write_text('{"status": "ok"}\n', encoding="utf-8")
    (run_dir / "scenario.yaml").write_text(
        "name: test-scenario\nmode: counterfactual\n", encoding="utf-8"
    )
    (run_dir / "plots").mkdir()
    (run_dir / "plots" / "outcome.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
    (run_dir / ".env").write_text("ANTHROPIC_API_KEY=secret-key\n", encoding="utf-8")
    (run_dir / "trajectory_000").mkdir()
    (run_dir / "trajectory_000" / "trajectory.json").write_text(
        '{"trajectory_id": 0, "steps": []}\n', encoding="utf-8"
    )
    return run_dir


def _rewrite_zip(
    src_zip: Path,
    dst_zip: Path,
    *,
    replace: dict[str, bytes] | None = None,
    drop: set[str] | None = None,
    extra: list[tuple[zipfile.ZipInfo | str, bytes]] | None = None,
) -> Path:
    replace = replace or {}
    drop = drop or set()
    extra = extra or []
    with zipfile.ZipFile(src_zip, "r") as zin, zipfile.ZipFile(dst_zip, "w") as zout:
        for info in zin.infolist():
            if info.filename in drop:
                continue
            data = replace.get(info.filename, zin.read(info.filename))
            new_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
            new_info.compress_type = zipfile.ZIP_DEFLATED
            new_info.external_attr = info.external_attr
            zout.writestr(new_info, data)
        for entry, payload in extra:
            zout.writestr(entry, payload)
    return dst_zip


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "minimal_agora.cli", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_single_run_bundle_and_verify(tmp_path: Path) -> None:
    run_dir = _make_run_dir(tmp_path)
    out_zip = tmp_path / "out" / "run_bundle.zip"

    result = create_research_bundle(run_dir, out_zip)
    assert out_zip.is_file()
    assert result["bundle_type"] == "run"
    assert result["scenario_file"] == "scenario.yaml"

    expected_scenario_sha = hashlib.sha256((run_dir / "scenario.yaml").read_bytes()).hexdigest()
    assert result["scenario_sha256"] == expected_scenario_sha

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
        assert {
            "brief.md",
            "dashboard.html",
            "report.json",
            "scenario.yaml",
            "plots/outcome.png",
            "repro_manifest.json",
        } <= names
        assert ".env" not in names
        assert "trajectory_000/trajectory.json" not in names

        manifest = json.loads(zf.read("repro_manifest.json").decode("utf-8"))

    for key in (
        "schema_version",
        "created_at",
        "minimal_agora_version",
        "python_version",
        "file_count",
        "files",
    ):
        assert key in manifest
    assert manifest["file_count"] == len(manifest["files"]) == 5
    assert manifest["scenario_sha256"] == expected_scenario_sha

    verification = verify_research_bundle(out_zip)
    assert verification["valid"] is True
    assert verification["checked_files"] == 5
    assert verification["errors"] == []

    # Now include trajectories
    out_zip2 = tmp_path / "out" / "run_bundle_with_traj.zip"
    result2 = create_research_bundle(run_dir, out_zip2, include_trajectories=True)
    assert result2["file_count"] == 6
    with zipfile.ZipFile(out_zip2, "r") as zf:
        assert "trajectory_000/trajectory.json" in zf.namelist()
        assert ".env" not in zf.namelist()

    verification2 = verify_research_bundle(out_zip2)
    assert verification2["valid"] is True
    assert verification2["checked_files"] == 6


def test_sweep_bundle_and_verify(tmp_path: Path) -> None:
    sweep_dir = tmp_path / "sweep_001"
    sweep_dir.mkdir()
    (sweep_dir / "sweep_summary.json").write_text('{"runs": 1}\n', encoding="utf-8")
    (sweep_dir / "sweep_summary.md").write_text("# Sweep Summary\n", encoding="utf-8")
    (sweep_dir / "comparison_dashboard.html").write_text(
        "<html>Comparison</html>\n", encoding="utf-8"
    )
    (sweep_dir / "index.html").write_text("<html>Index</html>\n", encoding="utf-8")

    child = sweep_dir / "sweep_00_a"
    child.mkdir()
    (child / "dashboard.html").write_text("<html>Child Dashboard</html>\n", encoding="utf-8")
    (child / "brief.md").write_text("# Child Brief\n", encoding="utf-8")
    (child / "report.json").write_text('{"child": "a"}\n', encoding="utf-8")

    out_zip = tmp_path / "sweep_bundle.zip"
    result = create_research_bundle(sweep_dir, out_zip)
    assert result["bundle_type"] == "sweep"
    assert result["scenario_file"] == "sweep_summary.json"

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
    assert {
        "sweep_summary.json",
        "sweep_summary.md",
        "comparison_dashboard.html",
        "index.html",
        "sweep_00_a/dashboard.html",
        "sweep_00_a/brief.md",
        "sweep_00_a/report.json",
        "repro_manifest.json",
    } <= names

    verification = verify_research_bundle(out_zip)
    assert verification["valid"] is True
    assert verification["checked_files"] == 7


def test_symlinks_and_empty_dir_containment(tmp_path: Path) -> None:
    outside_secret = tmp_path / "outside_secret.yaml"
    outside_secret.write_text("secret: do-not-leak\n", encoding="utf-8")

    outside_dir = tmp_path / "outside_run"
    outside_dir.mkdir()
    (outside_dir / "report.json").write_text('{"leaked": true}\n', encoding="utf-8")

    run_dir = _make_run_dir(tmp_path)
    (run_dir / "leak.yaml").symlink_to(outside_secret)
    (run_dir / "linked_child").symlink_to(outside_dir)

    out_zip = tmp_path / "contained.zip"
    create_research_bundle(run_dir, out_zip)
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
    assert "leak.yaml" not in names
    assert "linked_child/report.json" not in names
    assert verify_research_bundle(out_zip)["valid"] is True

    # Bundling a symlink source_dir must fail
    symlink_source = tmp_path / "symlink_run"
    symlink_source.symlink_to(run_dir)
    with pytest.raises(ValueError, match="symlink"):
        create_research_bundle(symlink_source, tmp_path / "bad_symlink.zip")

    # Bundling an empty directory must fail
    empty_dir = tmp_path / "empty_run"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="No bundleable research artifacts"):
        create_research_bundle(empty_dir, tmp_path / "empty.zip")


def test_verify_detects_tampering_missing_and_extra_files(tmp_path: Path) -> None:
    run_dir = _make_run_dir(tmp_path)
    clean_zip = tmp_path / "clean.zip"
    create_research_bundle(run_dir, clean_zip)

    # 1. Tamper with a file byte
    tampered_zip = _rewrite_zip(
        clean_zip,
        tmp_path / "tampered.zip",
        replace={"brief.md": b"# Brief\nTampered findings.\n"},
    )
    tampered_report = verify_research_bundle(tampered_zip)
    assert tampered_report["valid"] is False
    assert len(tampered_report["mismatched_files"]) == 1
    assert tampered_report["mismatched_files"][0]["path"] == "brief.md"

    # 2. Add an unmanifested extra file
    extra_zip = _rewrite_zip(
        clean_zip,
        tmp_path / "extra.zip",
        extra=[("rogue.txt", b"unexpected")],
    )
    extra_report = verify_research_bundle(extra_zip)
    assert extra_report["valid"] is False
    assert "rogue.txt" in extra_report["unexpected_files"]

    # 3. Remove a manifested file
    missing_zip = _rewrite_zip(
        clean_zip,
        tmp_path / "missing.zip",
        drop={"report.json"},
    )
    missing_report = verify_research_bundle(missing_zip)
    assert missing_report["valid"] is False
    assert "report.json" in missing_report["missing_files"]


def test_verify_detects_zip_slip_and_symlink_entries_and_bad_archives(tmp_path: Path) -> None:
    run_dir = _make_run_dir(tmp_path)
    clean_zip = tmp_path / "clean.zip"
    create_research_bundle(run_dir, clean_zip)

    # Zip-slip path entry
    zip_slip = _rewrite_zip(
        clean_zip,
        tmp_path / "zip_slip.zip",
        extra=[("../escape.txt", b"pwned")],
    )
    slip_report = verify_research_bundle(zip_slip)
    assert slip_report["valid"] is False
    assert "../escape.txt" in slip_report["unsafe_entries"]

    # Symlink ZIP entry
    sym_info = zipfile.ZipInfo(filename="symlink_entry", date_time=(2026, 1, 1, 0, 0, 0))
    sym_info.external_attr = (stat.S_IFLNK | 0o777) << 16
    sym_zip = _rewrite_zip(
        clean_zip,
        tmp_path / "sym_entry.zip",
        extra=[(sym_info, b"/etc/passwd")],
    )
    sym_report = verify_research_bundle(sym_zip)
    assert sym_report["valid"] is False
    assert "symlink_entry" in sym_report["unsafe_entries"]

    # Missing archive
    missing_report = verify_research_bundle(tmp_path / "does_not_exist.zip")
    assert missing_report["valid"] is False
    assert missing_report["errors"]

    # Corrupted archive
    corrupt_zip = tmp_path / "corrupt.zip"
    corrupt_zip.write_bytes(b"not a zip archive at all")
    corrupt_report = verify_research_bundle(corrupt_zip)
    assert corrupt_report["valid"] is False
    assert corrupt_report["errors"]


def test_cli_bundle_and_verify_bundle(tmp_path: Path) -> None:
    run_dir = _make_run_dir(tmp_path)
    out_zip = tmp_path / "cli_bundle.zip"

    bundle_proc = _run_cli("bundle", str(run_dir), "--out", str(out_zip), "--format", "json")
    assert bundle_proc.returncode == 0, bundle_proc.stderr
    bundle_payload = json.loads(bundle_proc.stdout)
    assert bundle_payload["bundle_type"] == "run"
    assert bundle_payload["file_count"] == 5
    assert Path(bundle_payload["archive"]) == out_zip

    verify_proc = _run_cli("verify-bundle", str(out_zip), "--format", "json")
    assert verify_proc.returncode == 0, verify_proc.stderr
    verify_payload = json.loads(verify_proc.stdout)
    assert verify_payload["valid"] is True

    tampered_zip = _rewrite_zip(
        out_zip,
        tmp_path / "cli_tampered.zip",
        replace={"report.json": b'{"status": "tampered"}\n'},
    )
    tampered_proc = _run_cli("verify-bundle", str(tampered_zip), "--format", "json")
    assert tampered_proc.returncode == 1
    tampered_payload = json.loads(tampered_proc.stdout)
    assert tampered_payload["valid"] is False
    assert tampered_payload["mismatched_files"][0]["path"] == "report.json"


def test_codex_qa_null_manifest_output_inside_source_and_unrelated_yaml(tmp_path: Path) -> None:
    run_dir = _make_run_dir(tmp_path)
    (run_dir / "secrets.yaml").write_text("api_key: super-secret\n")

    # Reject writing archive inside source directory
    with pytest.raises(ValueError, match="outside source directory"):
        create_research_bundle(run_dir, run_dir / "report.json")

    out_zip = tmp_path / "safe.zip"
    res = create_research_bundle(run_dir, out_zip)
    packaged = {f["path"] for f in res["manifest"]["files"]}
    assert "secrets.yaml" not in packaged
    assert "scenario.yaml" in packaged

    # JSON null manifest must NOT bypass verification
    null_zip = _rewrite_zip(
        out_zip, tmp_path / "null_manifest.zip", replace={"repro_manifest.json": b"null"}
    )
    report = verify_research_bundle(null_zip)
    assert report["valid"] is False
    assert any("JSON object" in err for err in report["errors"])
