from click.testing import CliRunner

from chatvideo import __version__
from chatvideo.cli import main


def test_help_lists_workbench_commands():
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    for name in ("serve", "channels", "kling", "video", "job", "concat", "worker", "--tree", "--tree-brief"):
        assert name in result.output


def test_version_option_reports_package_version():
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0
    assert f"chatvideo, version {__version__}" in result.output


def test_tree_and_brief_tree_share_nodes():
    full = CliRunner().invoke(main, ["--tree"])
    brief = CliRunner().invoke(main, ["--tree-brief"])
    assert full.exit_code == brief.exit_code == 0
    assert full.output.splitlines()[0] == brief.output.splitlines()[0] == "chatvideo"
    for name in ("gen", "serve", "worker"):
        assert name in full.output and name in brief.output
    assert "<PROMPT>" in full.output and "<PROMPT>" not in brief.output


def test_channels_lists_reserved_and_unconfigured(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATVIDEO_HOME", str(tmp_path))
    for key in ("CHATVIDEO_ARK_API_KEY", "CHATVIDEO_KLING_ACCESS_KEY"):
        monkeypatch.delenv(key, raising=False)
    result = CliRunner().invoke(main, ["channels", "--json"])
    assert result.exit_code == 0, result.output
    assert '"kling:kling-4.0"' in result.output
    assert '"unconfigured"' in result.output
    assert '"unintegrated"' in result.output

def test_no_image_generation_in_video():
    assert "image" not in main.commands
    assert CliRunner().invoke(main, ["image", "gen", "x"]).exit_code == 2


def test_kling_generation_requires_explicit_opt_in(monkeypatch):
    calls = []
    monkeypatch.setattr("chatvideo.cli._kling", lambda *args: calls.append(args))
    args = ["kling", "gen", "rain", "--duration", "8"]
    preview = CliRunner().invoke(main, args)
    assert preview.exit_code == 0 and '"submitted": false' in preview.output
    assert calls == []
    assert CliRunner().invoke(main, args + ["--submit"]).exit_code == 0
    assert calls == [("text_to_video", "--model", "kling-video-v4_5_preview", "--prompt", "rain", "--duration", "8")]
