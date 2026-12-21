"""Offline protocol tests. The stand-in executable permits query_tasks only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
import pytest
from click.testing import CliRunner

from chatvideo.cli import main


@pytest.fixture
def fake(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("This executable fixture uses a POSIX shebang")
    exe = tmp_path / "kling"
    exe.write_text(f"#!{sys.executable}\n" + r'''
from pathlib import Path
import json, os, sys

root = Path(__file__).parent
cmd, task, *args = sys.argv[1:]
assert os.environ["KLING_NONINTERACTIVE"] == "1"
with (root / "calls").open("a") as f:
    f.write(json.dumps([cmd, task, *args]) + "\n")
assert cmd == "query_tasks"
print("secret-private-token", file=sys.stderr)
url = "https://example.invalid/work.mp4?sig=secret-private-token"
output = Path(args[args.index("--output") + 1]) if "--output" in args else None
poll = any(x.startswith("--poll=") for x in args)
if task == "broken":
    print(url)
    sys.exit(1)
if task == "denied":
    print(json.dumps({"ok": False, "body": {"error": url}}))
    sys.exit(1)
if task in ("slow", "later") and not poll:
    print(json.dumps({"ok": True, "body": {"status": "processing", "previewUrl": url}}))
    sys.exit()
if task == "slow":
    print(json.dumps({"ok": False, "body": {"timedOut": True, "error": url}}))
    sys.exit(1)
works, downloaded = [], []
for index in range(2 if task in ("two", "missing") else 1):
    work = {"url": url, "status": "succeeded"}
    if task != "marked" and not (task == "fallback" and output):
        work["urlWithoutWatermark"] = url + "&clean=true"
    works.append(work)
    if not output or (task == "missing" and index):
        continue
    dst = output / f"{task}-{index+1}.mp4"
    if task == "escape":
        dst = root / "sample.mp4"
    elif task == "link":
        dst.symlink_to(root / "sample.mp4")
    else:
        dst.write_bytes(b"not a movie" if task == "invalid" else (root / "sample.mp4").read_bytes())
    downloaded.append({"generationId": task, "index": index, "path": str(dst), "bytes": dst.stat().st_size})
result = {"generationId": task, "status": "success", "works": works}
if task == "mismatch":
    result["generationId"] = "other"
if task == "failed":
    result["status"] = "failed"
if poll:
    result = {"polled": True, "timedOut": False, "generations": [
        {"generationId": task, "status": "success", "result": result}]}
result["downloaded"] = downloaded
print(json.dumps({"ok": True, "status": 200, "body": result}))
''', encoding="utf-8")
    exe.chmod(0o700)
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=s=32x32",
                    "-frames:v", "2", "-threads", "1", "-c:v", "mpeg4", str(tmp_path / "sample.mp4")],
                   check=True, timeout=12)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.chdir(tmp_path)
    return tmp_path


def invoke(*args, exit_code=0):
    result = CliRunner().invoke(main, ["kling", "collect", "--out", "takes", *args])
    assert result.exit_code == exit_code, result.output
    assert "secret-private-token" not in result.output
    assert "https://" not in result.output
    return result.output if exit_code == 2 else json.loads(result.output)


def calls():
    return [json.loads(line) for line in Path("calls").read_text().splitlines()]


def test_manifest_resume_and_no_clobber(fake):
    Path("shots.json").write_text('{"开头":"two","02":"later"}', encoding="utf-8")
    report = invoke("--manifest", "shots.json", "--poll", "8")
    assert report["ok"] and len(report["shots"]["开头"]["files"]) == 2
    assert report["shots"]["开头"]["files"][1]["path"] == "开头/02.mp4"
    assert [c[:2] for c in calls()] == [["query_tasks", "two"], ["query_tasks", "later"],
                                      ["query_tasks", "later"]]
    assert "--poll=8" in calls()[-1]
    assert sorted(p.name for p in Path("takes/开头").iterdir()) == ["01.mp4", "02.mp4", "receipt.json"]
    for receipt in Path("takes").glob("*/receipt.json"):
        assert "secret-private-token" not in receipt.read_text()
    assert invoke("开头=two")["shots"]["开头"]["status"] == "cached"
    assert invoke("开头=take2", exit_code=1)["shots"]["开头"]["status"] == "output_conflict"
    assert invoke("开头=two", "--no-watermark", exit_code=1)["shots"]["开头"]["status"] == "output_conflict"
    path = Path("takes/开头/02.mp4")
    path.write_bytes(b"edited")
    assert invoke("开头=two", exit_code=1)["shots"]["开头"]["status"] == "checksum_mismatch"
    assert path.read_bytes() == b"edited" and len(calls()) == 3


def test_strict_checks_both_queries_and_preserves_successes(fake):
    report = invoke("a=marked", "b=fallback", "c=two", "--no-watermark", exit_code=1)
    assert not report["ok"]
    assert [r["status"] for r in report["shots"].values()] == [
        "no_watermark_unavailable", "no_watermark_unavailable", "saved"]
    assert list(Path("takes").iterdir()) == [Path("takes/c")]
    assert all("--no-watermark" in c for c in calls() if "--output" in c)
    assert all("--output" not in c for c in calls() if c[1] == "marked")
    assert invoke("c=two", "--no-watermark")["shots"]["c"]["status"] == "cached"


def test_partial_failures_and_requery(fake):
    report = invoke("1=broken", "2=slow", "3=denied", "4=failed", "5=missing", "6=invalid",
                    "7=escape", "8=link", "9=mismatch", "10=two", "--poll", "2", exit_code=1)
    assert [r["status"] for r in report["shots"].values()] == [
        "invalid_response", "timeout", "query_failed", "incomplete_task", "incomplete_download",
        "invalid_video", "unexpected_download", "invalid_file", "wrong_generation", "saved"]
    assert list(Path("takes").iterdir()) == [Path("takes/10")]
    assert Path("sample.mp4").exists()
    assert all(c[0] == "query_tasks" for c in calls())
    assert calls()[-1][1] == "slow"
    assert invoke("x=later", exit_code=1)["shots"]["x"]["status"] == "pending"
    assert invoke("x=later", "--poll", "3")["shots"]["x"]["status"] == "saved"


def test_bare_id_does_not_leak_into_local_paths_or_output(fake):
    report = invoke("secret-private-token")
    shot, = report["shots"]
    assert shot.startswith("task-") and "secret" not in shot
    assert (Path("takes") / shot / "01.mp4").exists()


def test_reject_invalid_input_before_any_query(fake):
    Path("duplicate.json").write_text('{"01":"one","01":"two"}')
    Path("list.json").write_text('[["01", "two"]]')
    for args in [[], ["--manifest", "duplicate.json"], ["--manifest", "list.json"],
                 ["A=one", "a=two"], ["one", "--manifest", "missing"], ["one", "--poll", "3601"],
                 ["a=--submit"], ["a=one", "../x=two"], ["a=https://example.invalid/?sig=secret-private-token"]]:
        invoke(*args, exit_code=2)
    assert not Path("calls").exists()


def test_timeout_is_per_task_and_redacted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("chatvideo.kling_collect.shutil.which", lambda name: "kling")
    def fail(cmd, **kw):
        assert kw["timeout"] == 150 and kw["stdin"] == subprocess.DEVNULL
        raise subprocess.TimeoutExpired(cmd, 150, output=b"secret-private-token")
    monkeypatch.setattr("chatvideo.kling_collect.subprocess.run", fail)
    report = invoke("s1=one", "s2=two", exit_code=1)
    assert all(x["status"] == "timeout" for x in report["shots"].values())
