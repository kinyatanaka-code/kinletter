"""worker の見張り役（ロボットPCで動く）

worker を「見張り役（親）」と「書く係（子）」に分ける。
  ・子が「更新・再起動」の合図で終わったら（終了コード10）、親が git pull で最新版を取り込み、
    ライブラリが変わっていれば入れ直して、子を一時停止の状態で起動し直す
  ・子が思わぬ理由で落ちたら、15秒待って一時停止の状態で起動し直す
  ・子が普通に終わったら（Ctrl+C など）、親も終わる

スタートアップ（Windows の自動起動）には何も登録しない。会社のセキュリティソフトが
スタートアップへの登録を脅威として止めるため（2026-12-06 SentinelOne で確認）。
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .jobs import RESTART_EXIT_CODE
from .settings import ROOT

CRASH_WAIT = 15.0


def _hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def self_update(log: Callable[[str], None] = print, run=subprocess.run) -> None:
    """git pull で最新版を取り込み、pyproject.toml が変わっていればライブラリを入れ直す。失敗しても止めない。"""
    before = _hash(ROOT / "pyproject.toml")
    if (ROOT / ".git").exists():
        log("最新版を取り込んでいます（git pull）…")
        r = run(["git", "pull", "--ff-only"], cwd=ROOT, capture_output=True, text=True)
        out = (r.stdout or "") + (r.stderr or "")
        log(out.strip()[-400:] or "（変更なし）")
        if r.returncode != 0:
            log("取り込みに失敗しました。いまの版のまま起動し直します")
    if _hash(ROOT / "pyproject.toml") != before:
        log("ライブラリを入れ直しています（数分かかります）…")
        r = run([sys.executable, "-m", "pip", "install", "-e", ".[ai,sheets,dev]"], cwd=ROOT,
                capture_output=True, text=True)
        if r.returncode != 0:
            log("ライブラリの入れ直しに失敗しました: " + ((r.stderr or "")[-300:]))
        else:
            deps = ROOT / ".venv" / ".deps_ok"
            if deps.parent.exists():                      # START.bat が次回また入れ直さないように
                try:
                    deps.write_text(hashlib.sha256((ROOT / "pyproject.toml").read_bytes()).hexdigest().upper())
                except OSError:
                    pass


def supervise(child_args: list[str], start_paused: bool, log: Callable[[str], None] = print,
              call=subprocess.call, update=self_update, sleep=time.sleep) -> int:
    """子の worker を動かし続ける。返り値は最後の終了コード。"""
    paused = start_paused
    while True:
        args = [sys.executable, "-m", "kinletter", "worker", "--child"] + child_args
        if paused:
            args.append("--paused")
        try:
            rc = call(args, cwd=ROOT)
        except KeyboardInterrupt:
            return 0
        if rc == 0:
            return 0
        paused = True                                    # 起動し直したあとは、人が「再開」を押すまで書かない
        if rc == RESTART_EXIT_CODE:
            log("更新・再起動の合図を受けました")
            update(log)
        else:
            log(f"worker が止まりました（終了コード {rc}）。{CRASH_WAIT:.0f}秒後に起動し直します")
            try:
                sleep(CRASH_WAIT)
            except KeyboardInterrupt:
                return rc
