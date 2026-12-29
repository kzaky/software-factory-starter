import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.jobs import STAGES, JobList  # noqa: E402


def test_a_new_job_is_booked():
    jobs = JobList()
    job = jobs.add("Robin", "red road bike")
    assert (job.id, job.stage) == (1, "booked")


def test_a_job_needs_a_customer_and_a_bike():
    with pytest.raises(ValueError):
        JobList().add(" ", "bike")


def test_a_job_moves_one_stage_at_a_time_and_stops_at_collected():
    jobs = JobList()
    job = jobs.add("Robin", "red road bike")
    for stage in STAGES[1:]:
        assert jobs.advance(job.id).stage == stage
    with pytest.raises(ValueError):
        jobs.advance(job.id)


def test_collected_jobs_leave_the_waiting_list():
    jobs = JobList()
    a, b = jobs.add("Robin", "road bike"), jobs.add("Sam", "cargo bike")
    for _ in STAGES[1:]:
        jobs.advance(a.id)
    assert [j.id for j in jobs.waiting()] == [b.id]


def test_a_note_is_kept_on_its_job_in_the_order_it_was_left():
    jobs = JobList()
    job = jobs.add("Robin", "red road bike")
    jobs.add_note(job.id, " rear tyre on order ")
    jobs.add_note(job.id, "tyre arrived")
    assert job.notes == ["rear tyre on order", "tyre arrived"]


def test_an_empty_note_is_refused():
    jobs = JobList()
    job = jobs.add("Robin", "red road bike")
    with pytest.raises(ValueError):
        jobs.add_note(job.id, "  ")
    assert job.notes == []
