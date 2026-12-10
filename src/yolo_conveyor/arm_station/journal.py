"""Local SQLite journal. Reserve IDs durably before side effects."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..bearing_replay.contracts import valid_id


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, recipe TEXT NOT NULL,
                status TEXT NOT NULL, report TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, job TEXT NOT NULL,
                phase TEXT NOT NULL, status TEXT NOT NULL);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=2)
        try:
            with db:
                yield db
        finally:
            db.close()

    def begin(self, job, recipe):
        if not valid_id(job) or len(job) > 80:
            raise ValueError("invalid job ID")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT recipe,status,report FROM jobs WHERE id=?", (job,)
            ).fetchone()
            if row:
                if row[0] != recipe:
                    raise ValueError("job ID payload conflict")
                return json.loads(row[2])
            if db.execute(
                "SELECT 1 FROM jobs WHERE status IN ('ACTIVE','UNKNOWN')"
            ).fetchone():
                raise ValueError("station locked by active or unresolved job")
            report = {
                "job_id": job,
                "scenario": recipe,
                "status": "ACTIVE",
                "phase": "WAIT_TASK",
                "reason": None,
                "physical_completed": False,
                "physical_gate": "CLOSED",
                "states": [],
                "observations": [],
                "actions": [],
            }
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?)",
                (job, recipe, "ACTIVE", json.dumps(report)),
            )
            return None

    def save(self, report):
        with self.db() as db:
            db.execute(
                "UPDATE jobs SET status=?,report=? WHERE id=?",
                (
                    report["status"],
                    json.dumps(report, allow_nan=False),
                    report["job_id"],
                ),
            )

    def action(self, job, phase, status):
        key = job + "-" + phase
        with self.db() as db:
            if status == "ACCEPTED":
                db.execute(
                    "INSERT INTO actions VALUES (?,?,?,?)", (key, job, phase, status)
                )
            else:
                if (
                    db.execute(
                        "UPDATE actions SET status=? WHERE id=? AND status='ACCEPTED'",
                        (status, key),
                    ).rowcount
                    != 1
                ):
                    raise ValueError("action already consumed")

    def latest(self):
        with self.db() as db:
            row = db.execute(
                "SELECT report FROM jobs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            result = json.loads(row[0])
            saved = {a["id"]: a for a in result.get("actions", [])}
            result["actions"] = [
                {**saved.get(a, {}), "id": a, "phase": b, "status": c}
                for a, b, c in db.execute(
                    "SELECT id,phase,status FROM actions WHERE job=? ORDER BY rowid",
                    (result["job_id"],),
                )
            ]
            return result

    def recover_abandoned(self):
        """Only the exclusive console owner calls this at start; never resume a trajectory."""
        with self.db() as db:
            for job, payload in db.execute(
                "SELECT id,report FROM jobs WHERE status='ACTIVE'"
            ).fetchall():
                report = json.loads(payload)
                report["interrupted_phase"] = report["phase"]
                saved = {a["id"]: a for a in report.get("actions", [])}
                report["actions"] = [
                    {
                        **saved.get(a, {}),
                        "id": a,
                        "phase": b,
                        "status": "UNKNOWN" if c == "ACCEPTED" else c,
                    }
                    for a, b, c in db.execute(
                        "SELECT id,phase,status FROM actions WHERE job=? ORDER BY rowid",
                        (job,),
                    )
                ]
                report.update(
                    status="UNKNOWN",
                    phase="HOLD",
                    reason="previous_session_interrupted",
                )
                db.execute(
                    "UPDATE jobs SET status='UNKNOWN',report=? WHERE id=?",
                    (json.dumps(report), job),
                )
            db.execute("UPDATE actions SET status='UNKNOWN' WHERE status='ACCEPTED'")

    def locked(self):
        with self.db() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM jobs WHERE status IN ('ACTIVE','UNKNOWN')"
                ).fetchone()
            )

    def retire_simulation(self):
        """Called only after an explicit offline reset and destruction of the old simulator."""
        with self.db() as db:
            for job, payload in db.execute(
                "SELECT id, report FROM jobs WHERE status IN ('ACTIVE','UNKNOWN')"
            ).fetchall():
                r = json.loads(payload)
                if r["status"] == "ACTIVE":
                    r.update(
                        interrupted_phase=r["phase"],
                        status="UNKNOWN",
                        phase="HOLD",
                        reason="previous_session_interrupted",
                    )
                r["simulation_session_retired"] = True
                db.execute(
                    "UPDATE jobs SET status='RETIRED', report=? WHERE id=?",
                    (json.dumps(r), job),
                )
            db.execute("UPDATE actions SET status='UNKNOWN' WHERE status='ACCEPTED'")
