"""キューと worker（ロボットなし）"""
import json
from dataclasses import replace

from kinletter.jobs import CANCELLED, DONE, DRAFT, ERROR, PRINTING, QUEUED, Job
from kinletter.jobs.sqlite import SQLiteQueue
from kinletter.machine import MachineError
from kinletter.machine.fake import FakeMachine
from kinletter.settings import load_settings, save_calibration
from kinletter.worker import Worker

from .conftest import BODY


def _worker(q, m, s):
    return Worker(q, m, s, log=lambda _: None, sleep=lambda _: None)


def test_queue_claim_order(tmp_path):
    q = SQLiteQueue(tmp_path / "q.db")
    a = q.add(Job(company="A", body=BODY))
    q.add(Job(company="B", body=BODY, status=DRAFT))
    c = q.add(Job(company="C", body=BODY))
    assert q.claim_next().id == a.id
    assert q.get(a.id).status == PRINTING
    assert q.claim_next().id == c.id
    assert q.claim_next() is None               # draft は取らない


def test_worker_writes_job(tmp_path, s):
    q, m = SQLiteQueue(tmp_path / "q.db"), FakeMachine()
    job = q.add(Job(company="株式会社テスト", recipient="山田太郎", body=BODY))
    assert _worker(q, m, s).step()
    done = q.get(job.id)
    assert done.status == DONE and done.done_copies == 1
    assert any("Z" in ln for ln in m.lines)


def test_worker_refuses_overflow_without_moving(tmp_path, s):
    q, m = SQLiteQueue(tmp_path / "q.db"), FakeMachine()
    job = q.add(Job(company="株式会社テスト", body=BODY * 6))
    _worker(q, m, s).step()
    assert q.get(job.id).status == ERROR
    assert m.programs == []


def test_worker_pauses_after_machine_failure(tmp_path, s, monkeypatch):
    monkeypatch.setattr("kinletter.machine.time.sleep", lambda _: None)
    q, m = SQLiteQueue(tmp_path / "q.db"), FakeMachine(fail_times=99)
    job = q.add(Job(company="株式会社テスト", body=BODY))
    q.add(Job(company="次の会社", body=BODY))
    w = _worker(q, m, s)
    w.step()
    assert q.get(job.id).status == ERROR
    assert w.control.paused
    assert not w.step()                         # 止まったまま、次の注文に進まない
    assert len(q.list(statuses=(QUEUED,))) == 1
    q.send_action("resume")
    m.fail_times = 0
    assert w.step()


def _signal_when_waiting(q, action):
    """worker が「紙の交換待ち」になったときだけ合図を返す（書いている最中の合図は無視される）。"""
    state = {"s": ""}
    real_set = q.set_worker_state

    def set_state(st, job_id=""):
        state["s"] = st
        real_set(st, job_id)

    q.set_worker_state = set_state
    q.take_action = lambda: action if state["s"] == "紙の交換待ち" else ""


def test_worker_waits_for_next_between_copies(tmp_path, s):
    s = replace(s, confirm_each_sheet=True)
    q, m = SQLiteQueue(tmp_path / "q.db"), FakeMachine()
    job = q.add(Job(company="株式会社テスト", body=BODY, copies=2))
    _signal_when_waiting(q, "next")
    _worker(q, m, s).step()
    assert q.get(job.id).done_copies == 2 and q.get(job.id).status == DONE


def test_cancel_during_paper_wait(tmp_path, s):
    s = replace(s, confirm_each_sheet=True)
    q, m = SQLiteQueue(tmp_path / "q.db"), FakeMachine()
    job = q.add(Job(company="株式会社テスト", body=BODY, copies=2))
    _signal_when_waiting(q, "cancel")
    _worker(q, m, s).step()
    assert q.get(job.id).status == CANCELLED and q.get(job.id).done_copies == 1


def test_pony_calibration_is_readable(tmp_path):
    (tmp_path / "s.toml").write_text("[pen]\nfeed = 5000\n", encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({"FRAME_X0": 1.5, "RULE_PITCH": 8.75, "PEN_UP_Z": 5.8}))
    st = load_settings(tmp_path / "s.toml", tmp_path / "c.json")
    assert (st.feed, st.frame_x0, st.rule_pitch, st.pen_up_z) == (5000, 1.5, 8.75, 5.8)
    st2 = save_calibration(st, tmp_path / "c.json", frame_x0=2.0)
    assert st2.frame_x0 == 2.0 and json.loads((tmp_path / "c.json").read_text())["frame_x0"] == 2.0
