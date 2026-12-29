"""The made-up app: a repair-job list for a bike shop.

It exists so the factory has something to plan, build, review and check.
It is deliberately tiny and has no database, no login and no network calls.
"""
from dataclasses import dataclass, field

STAGES = ("booked", "in_repair", "ready", "collected")


@dataclass
class Job:
    id: int
    customer: str
    bike: str
    stage: str = "booked"
    notes: list = field(default_factory=list)


class JobList:
    def __init__(self):
        self._jobs = {}
        self._next = 1

    def add(self, customer: str, bike: str) -> Job:
        if not customer.strip() or not bike.strip():
            raise ValueError("a job needs a customer and a bike")
        job = Job(self._next, customer.strip(), bike.strip())
        self._jobs[job.id] = job
        self._next += 1
        return job

    def advance(self, job_id: int) -> Job:
        """Move a job to its next stage. A collected job cannot move."""
        job = self._jobs[job_id]
        at = STAGES.index(job.stage)
        if at == len(STAGES) - 1:
            raise ValueError("this job is already collected")
        job.stage = STAGES[at + 1]
        return job

    def add_note(self, job_id: int, note: str) -> Job:
        """Leave a note on a job, such as a part on order. Empty notes are refused."""
        if not note.strip():
            raise ValueError("a note needs some text")
        job = self._jobs[job_id]
        job.notes.append(note.strip())
        return job

    def waiting(self) -> list:
        """Jobs the shop still holds, oldest first."""
        return [j for j in self._jobs.values() if j.stage != "collected"]
