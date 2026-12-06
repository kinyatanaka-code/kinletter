"""コマンドの自己診断"""
from dataclasses import replace

from kinletter import cli


class _FakeHttpQueue:
    def worker_state(self):
        return {"state": "停止中", "job": "", "at": ""}


def test_check_with_http_queue_returns_exit_code(s, monkeypatch, capsys):
    """クラウド接続のときも、診断は終了コード（数値）を返す（接続の中身を表示しない）。"""
    s = replace(s, queue="http", server_url="https://example.invalid", port="COM99")
    monkeypatch.setattr(cli, "open_queue", lambda _s: _FakeHttpQueue())
    code = cli.cmd_check(None, s)
    out = capsys.readouterr().out
    assert isinstance(code, int)
    assert "つながりました" in out and "HttpQueue" not in out
