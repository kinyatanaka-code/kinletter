"""設定（1か所に集約）

読み込む順番（後のものが勝つ）:
  1. このファイルの既定値（ポニーで実機確定した値）
  2. settings.toml          … みんな共通の設定（git で共有）
  3. settings.local.toml    … このPCだけの設定（git に入れない。ロボットPCの接続先など）
  4. calibration.json       … 校正で書き換わる値（git に入れない。無ければ calibration.example.json）
                              ポニーの calibration.json もキー名そのままで置ける
  5. 環境変数 KINLETTER_<キー名大文字>  … クラウド（Railway）で使う。例 KINLETTER_QUEUE=sqlite

モジュールの変数を実行中に書き換える作りはやめ、Settings を引数で渡す。
一時的に変えたいときは dataclasses.replace(settings, feed=3000) で新しい Settings を作る。
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

# プロジェクト直下（fonts/・settings.toml・secrets/ がある場所）。Docker では KINLETTER_ROOT=/app
ROOT = Path(os.environ.get("KINLETTER_ROOT") or Path(__file__).resolve().parent.parent)


@dataclass(frozen=True)
class Settings:
    # ── 接続 ──
    port: str = "auto"              # "auto" = CH340 を自動検出。"COM5" などで固定
    baud: int = 115200

    # ── ペン（Z軸・向きが逆：Z大で紙に着く）──
    pen_down_z: float = 9.0         # 紙に着く高さ
    pen_up_z: float = 6.8           # 書字中の上げ位置（down−up が浮き量）
    travel_lift: float = 9.0        # 書字以外の移動での浮き量(mm)
    pen_feed: int = 8000            # ペン上下の速さ
    feed: int = 6000                # 描画の速さ
    travel_feed: int = 0            # 渡りの速さ。0=G0(最高速)。脱調するなら値を入れる
    jog_feed: int = 3000            # 画面の矢印で動かすときの速さ
    dwell_up: float = 0.05          # ペン上げ後の待ち(秒)
    dwell_down: float = 0.02        # ペン下げ後の待ち(秒)

    # ── 安全網（この範囲外の座標を含む命令は送らない）──
    safe_x_min: float = -20.0
    safe_x_max: float = 215.0
    safe_y_min: float = -20.0
    safe_y_max: float = 300.0
    safe_z_min: float = -15.0       # ペンの高さ（Z）の範囲。この機体は Z が大きいほど紙に着く
    safe_z_max: float = 15.0
    park_x: float = 20.0            # 書き終わりに戻る位置
    park_y: float = 20.0

    # ── 便箋の書ける領域（機械座標mm）──
    frame_x0: float = 16.3
    frame_y0: float = 38.6
    frame_w: float = 131.7
    frame_h: float = 183.1
    text_dx: float = 0.0            # 枠はそのまま、文字だけずらす(mm)。+で右
    text_dy: float = 0.0            # +で上
    rule_pitch: float = 8.9         # 罫線の間隔(mm)。列をこのマスに置く
    over_tol: float = 0.3           # はみ出し判定の許容(mm)

    # ── 文字 ──
    font: str = "fonts/HitoriGothic.ttf"
    fit_h_max: float = 7.5          # 自動で試す最大の文字高さ(mm)
    fit_h_min: float = 5.0          # これ未満にはしない（収まらなければ書かない）
    kana_ratio: float = 5.0 / 7.0   # ひらがなの高さ ÷ 漢字の高さ
    char_shrink: float = 1.0        # 字だけ一律に小さくする(mm)。マス・字送りは変えない
    kana_adv_ratio: float = 0.76    # ひらがな同士の縦送り ÷ 漢字の高さ
    glyph_x: float = 0.90           # 字形の横比（少し縦長）
    glyph_y: float = 1.12

    # ── 傾き補正 ──
    skew_comp: float = 0.18         # 左端の下がり(mm) ÷ 全幅(mm)
    skew_x: float = 0.0             # 列の下端での左ずれ(mm) ÷ 列の高さ(mm)
    hidden_x: float = 0.0           # ロボットのくせ：座標で動かしたときの位置の答えのずれ(mm)。「左下」で測る
    hidden_y: float = 0.0

    # ── 手書きゆらぎ ──
    jit_pos: float = 0.10           # 文字位置のゆらぎ(mm)

    # ── 単線化の内部値 ──
    em_px: int = 256
    threshold: int = 100
    min_edge_px: int = 4
    sample_px: int = 3
    join_gap: float = 1.0           # この距離(mm)以内の線はペンを上げずに繋ぐ

    # ── 送信 ──
    chunk: int = 40                 # 何本ごとに区切って送るか（区切りで一時停止・中止を見る）
    rx_buffer: int = 128            # GRBL 受信バッファ
    retries: int = 6                # USB 切断時の再接続回数

    # ── 運用 ──
    confirm_each_sheet: bool = True  # 1枚書くごとに紙交換の合図(next)を待つ
    queue: str = "sqlite"            # "sqlite"（このPCの中）/"http"（クラウドの操作画面）/"sheets"
    db_path: str = "data/kinletter.db"
    sheets_id: str = ""              # queue="sheets" のときのスプレッドシートID
    sheets_key: str = "secrets/service_account.json"

    # ── 文面 ──
    letter_template: bool = False    # True で拝啓〜敬具・日付・差出人・宛名を自動で付ける。False は書いたとおりに書く
    sender: str = "株式会社ネオキャリア"
    ai_model: str = "claude-sonnet-5-5"

    # ── クラウド ──
    server_url: str = ""             # queue="http" のときの操作画面のURL（例 https://kinletter.up.railway.app）
    require_approval: bool = False   # True なら画面の依頼はいったん draft（承認待ち）にする

    # ─── 計算で決まる値 ───
    @property
    def travel_z(self) -> float:
        """書字以外の移動で使う退避高さ（Z小ほど上がる機体）。"""
        return round(self.pen_down_z - self.travel_lift, 2)

    @property
    def frame_right(self) -> float:
        return self.frame_x0 + self.frame_w

    @property
    def frame_top(self) -> float:
        return self.frame_y0 + self.frame_h

    def path(self, p: str) -> Path:
        """設定内の相対パスを、プロジェクト直下からのパスにする。"""
        q = Path(p)
        return q if q.is_absolute() else ROOT / q


# ポニーの calibration.json のキー → このプロジェクトのキー
PONY_KEYS = {
    "PEN_DOWN_Z": "pen_down_z", "PEN_UP_Z": "pen_up_z",
    "FRAME_X0": "frame_x0", "FRAME_Y0": "frame_y0", "FRAME_W": "frame_w", "FRAME_H": "frame_h",
    "TEXT_DX": "text_dx", "TEXT_DY": "text_dy", "RULE_PITCH": "rule_pitch",
    "SKEW_X": "skew_x", "SKEW_COMP": "skew_comp", "TRAVEL_FEED": "travel_feed",
}
# calibration.json で上書きしてよいキー（誤キーで他を壊さないためのホワイトリスト）
CALIB_KEYS = set(PONY_KEYS.values()) | {"hidden_x", "hidden_y"}

_FIELD_TYPES = {f.name: f.type for f in fields(Settings)}


def _coerce(key: str, value):
    t = _FIELD_TYPES[key]
    if t in ("float", float):
        return float(value)
    if t in ("int", int):
        return int(value)
    if t in ("bool", bool):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    return str(value)


def _flatten(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flatten(v))
        else:
            out[k] = v
    return out


def _read_toml(path: Path) -> dict:
    with open(path, "rb") as f:
        raw = _flatten(tomllib.load(f))
    unknown = [k for k in raw if k not in _FIELD_TYPES]
    if unknown:
        raise ValueError(f"{path.name} に知らないキーがあります: {', '.join(unknown)}")
    return {k: _coerce(k, v) for k, v in raw.items()}


def load_settings(settings_path: str | Path | None = None,
                  calibration_path: str | Path | None = None, env: dict | None = None) -> Settings:
    env = os.environ if env is None else env
    settings_path = Path(settings_path) if settings_path else ROOT / "settings.toml"
    values: dict = {}

    for p in (settings_path, settings_path.with_name("settings.local.toml")):
        if p.exists():
            values.update(_read_toml(p))

    if calibration_path:
        calibration_path = Path(calibration_path)
    else:
        calibration_path = ROOT / "calibration.json"
        if not calibration_path.exists():
            calibration_path = ROOT / "calibration.example.json"
    if calibration_path.exists():
        values.update(read_calibration(calibration_path))

    for key in _FIELD_TYPES:
        v = env.get("KINLETTER_" + key.upper())
        if v not in (None, ""):
            values[key] = _coerce(key, v)

    return replace(Settings(), **values)


def read_calibration(path: Path) -> dict:
    calib = json.loads(Path(path).read_text(encoding="utf-8"))
    return calibration_values(calib)


def calibration_values(calib: dict) -> dict:
    """校正の辞書（ポニーのキー名でもよい）→ Settings に入れてよい値だけ。"""
    out = {}
    for k, v in calib.items():
        key = PONY_KEYS.get(k, k)
        if key in CALIB_KEYS:
            out[key] = _coerce(key, v)
    return out


def calibration_of(settings: Settings) -> dict:
    return {k: getattr(settings, k) for k in sorted(CALIB_KEYS)}


def save_calibration(settings: Settings, calibration_path: str | Path | None = None, **changes) -> Settings:
    """校正値を calibration.json に保存し、反映済みの Settings を返す。"""
    bad = [k for k in changes if k not in CALIB_KEYS]
    if bad:
        raise ValueError(f"校正で変えられないキー: {', '.join(bad)}")
    calibration_path = Path(calibration_path) if calibration_path else ROOT / "calibration.json"
    new = replace(settings, **{k: _coerce(k, v) for k, v in changes.items()})
    data = calibration_of(new)
    calibration_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return new
