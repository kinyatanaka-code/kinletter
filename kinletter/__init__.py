"""kinletter — 手書き手紙マシン（Writing Robot T-A4 / GRBL）"""
__version__ = "0.1.0"


_version = None


def code_version() -> str:
    """いま動いているコードの版（git のコミットの先頭7文字）。画面でロボットPCと見比べる。"""
    global _version
    if _version is None:
        import os
        import subprocess
        from pathlib import Path
        v = os.environ.get("KINLETTER_VERSION") or os.environ.get("RAILWAY_GIT_COMMIT_SHA") or ""
        if not v:
            try:
                v = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent.parent,
                                   capture_output=True, text=True, timeout=5).stdout.strip()
            except Exception:
                v = ""
        _version = v[:7]
    return _version
