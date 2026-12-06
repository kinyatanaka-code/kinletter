"""worker の見張り役（更新・再起動と、落ちたときの起動し直し）"""
from kinletter.jobs import RESTART_EXIT_CODE
from kinletter.supervisor import supervise


def _run(codes):
    calls, updates, sleeps = [], [], []
    it = iter(codes)

    def call(args, cwd=None):
        calls.append(args)
        return next(it)

    rc = supervise([], start_paused=False, log=lambda _: None, call=call,
                   update=lambda log: updates.append(1), sleep=sleeps.append)
    return rc, calls, updates, sleeps


def test_restart_updates_and_starts_paused():
    rc, calls, updates, sleeps = _run([RESTART_EXIT_CODE, 0])
    assert rc == 0 and updates == [1] and not sleeps
    assert "--paused" not in calls[0] and "--paused" in calls[1]       # 起動し直したら一時停止で待つ
    assert all("--child" in c for c in calls)


def test_crash_waits_and_restarts_paused():
    rc, calls, updates, sleeps = _run([1, 1, 0])
    assert rc == 0 and not updates and sleeps == [15.0, 15.0] and len(calls) == 3
    assert "--paused" in calls[2]


def test_normal_exit_stops():
    rc, calls, _, _ = _run([0])
    assert rc == 0 and len(calls) == 1
