"""縦書きの折り返し（1段落 → 列のリスト）

ポニーの skeleton2gcode.wrap_columns の考え方をそのまま移植:
  ・1列 max_chars 文字まで。句読点の直後で折るのを優先（文の切れ目で折る）
  ・禁則：列頭に「、。」」などを置かない（前の列にぶら下げ）。列末に開き括弧を置かない
  ・「です。」だけの列のような、ちぎれた短い列ができたら、同じ列数のまま動的計画法で折り直す
"""
from __future__ import annotations

KINSOKU_HEAD = "、。，．」』）)！？!?ゝ々"     # 列頭に置かない
KINSOKU_TAIL = "「『（(〔［【〈《"            # 列末に置かない
CLAUSE_END = "、。」』）)！？!?"


def _greedy(para: str, max_chars: int) -> list[str]:
    cols, i = [], 0
    while i < len(para):
        hard = min(i + max_chars, len(para))
        end = hard
        if hard < len(para):
            for j in range(hard - 1, i, -1):          # 範囲内の最後の句読点の直後で折る
                if para[j] in "、。":
                    end = j + 1
                    break
        while end < len(para) and para[end] in KINSOKU_HEAD:   # ぶら下げ
            end += 1
        cols.append(para[i:end])
        i = end
    return cols


def _short_limit(para: str, max_chars: int, n_cols: int) -> int:
    """これより短い列は「ちぎれた列」（1列の35%・最低4字。段落が短ければその平均まで）。"""
    return min(len(para) // n_cols, max(4, -(-max_chars * 35 // 100)))


def _is_stray(para: str, i: int, j: int, short: int) -> bool:
    """para[i:j] が、言葉の途中から始まる短い列か。句の頭から始まり句読点で終わる短い列は自然なので除く。"""
    if j - i >= short:
        return False
    starts_clean = i == 0 or para[i - 1] in CLAUSE_END
    return not (starts_clean and para[j - 1] in CLAUSE_END)


def _balance(para: str, max_chars: int, n_cols: int) -> list[str] | None:
    L, M = len(para), max_chars
    short = _short_limit(para, M, n_cols)

    def fits(i, j):
        return j - i <= M or all(c in KINSOKU_HEAD for c in para[i + M:j])

    def cost(i, j):
        n = j - i
        c = 10.0 * (short - n) ** 2 if _is_stray(para, i, j, short) else 0.0
        if j == L:
            return c
        c += 0.3 * max(0, M - n)                  # 途中の列は下まで詰まっているほど自然
        last = para[j - 1]
        if last in CLAUSE_END and last != "、":
            c -= 8.0
        elif last == "、":
            c -= 5.0
        if last in KINSOKU_TAIL:
            c += 50.0
        return c

    INF = float("inf")
    best = [[INF] * (L + 1) for _ in range(n_cols + 1)]
    prev = [[-1] * (L + 1) for _ in range(n_cols + 1)]
    best[0][0] = 0.0
    for k in range(1, n_cols + 1):
        for j in range(1, L + 1):
            if j < L and para[j] in KINSOKU_HEAD:
                continue
            for i in range(max(0, j - M - 4), j):
                if best[k - 1][i] == INF or not fits(i, j):
                    continue
                v = best[k - 1][i] + cost(i, j)
                if v < best[k][j]:
                    best[k][j], prev[k][j] = v, i
    if best[n_cols][L] == INF:
        return None
    cols, j, k = [], L, n_cols
    while k > 0:
        i = prev[k][j]
        cols.append(para[i:j])
        j, k = i, k - 1
    return cols[::-1]


def wrap_paragraph(para: str, max_chars: int) -> list[str]:
    """1段落を列に折る。列数は貪欲法と同じ（＝文字の大きさは変わらない）まま、ちぎれ列だけ直す。"""
    para = para.rstrip()
    if not para:
        return []
    max_chars = max(1, max_chars)
    cols = _greedy(para, max_chars)
    n = len(cols)
    if n > 1:
        short = _short_limit(para, max_chars, n)
        pos, stray = 0, False
        for c in cols:
            stray = stray or _is_stray(para, pos, pos + len(c), short)
            pos += len(c)
        if stray:
            cols = _balance(para, max_chars, n) or cols
    return cols
