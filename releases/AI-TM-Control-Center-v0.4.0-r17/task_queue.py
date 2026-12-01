"""Persistent, explicitly operated queue for fixed local work and simulations."""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

TARGETS = {"local": "Yerel doğrulayıcı", "codex-01": "codex-pilot",
           "agy-claude": "agy-hook-pilot", "kaggle-gpu": "Kaggle GPU", "kaggle-tpu": "Kaggle TPU"}
ACTIVE = ("PENDING_APPROVAL", "QUEUED", "RUNNING")
TASK_ID = re.compile(r"[0-9a-f]{32}")


class Queue:
    def __init__(self, database, clock=time.time):
        self.database = Path(database)
        self.clock = clock

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.database, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks(
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, target TEXT NOT NULL,
                    priority INTEGER NOT NULL, timeout INTEGER NOT NULL, dependency TEXT REFERENCES tasks(id),
                    state TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
                    created REAL NOT NULL, result TEXT, lease TEXT, deadline REAL);
                CREATE TABLE IF NOT EXISTS reservations(
                    resource TEXT PRIMARY KEY, task TEXT UNIQUE NOT NULL REFERENCES tasks(id),
                    lease TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS routing(
                    task TEXT PRIMARY KEY REFERENCES tasks(id), decision TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks(id),
                    at REAL NOT NULL, state TEXT NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def event(self, db, task, state):
        db.execute("INSERT INTO events(task,at,state) VALUES(?,?,?)", (task, self.clock(), state))

    def finalize(self, db, task, state, result=None):
        db.execute("DELETE FROM reservations WHERE task=?", (task,))
        db.execute("UPDATE tasks SET state=?,result=?,deadline=NULL,lease=NULL WHERE id=?",
                   (state, result, task))
        self.event(db, task, state)

    def expire(self, db):
        for row in db.execute("SELECT id FROM tasks WHERE state='RUNNING' AND deadline<=?", (self.clock(),)):
            self.finalize(db, row["id"], "TIMED_OUT", "Lease süresi doldu.")

    def create(self, title, target, priority, timeout, dependency, request_id=None, decision=None):
        title = title.strip()
        priority, timeout = int(priority), int(timeout)
        if not title or len(title) > 100 or target not in TARGETS or not 1 <= priority <= 5 or not 5 <= timeout <= 120:
            raise ValueError("Görev alanları geçersiz.")
        if decision is not None and ((decision.get("chosen") or {}).get("target") != target
                                     or decision.get("mode") != "SIMULATION_ONLY"):
            raise ValueError("Geçersiz yönlendirme kararı.")
        task = request_id or uuid4().hex
        if not TASK_ID.fullmatch(task):
            raise ValueError("Geçersiz istek kimliği.")
        with self.transaction() as db:
            existing = db.execute("SELECT title,target,priority,timeout,dependency FROM tasks WHERE id=?", (task,)).fetchone()
            if existing:
                if tuple(existing) != (title, target, priority, timeout, dependency or None):
                    raise ValueError("Aynı istek kimliğinde görev içeriği değişti.")
                receipt = db.execute("SELECT decision FROM routing WHERE task=?", (task,)).fetchone()
                if bool(receipt) != (decision is not None):
                    raise ValueError("İstek kimliği başka bir oluşturma yolunda kullanıldı.")
                return task
            if dependency and (not TASK_ID.fullmatch(dependency) or not db.execute(
                    "SELECT 1 FROM tasks WHERE id=?", (dependency,)).fetchone()):
                raise ValueError("Bağımlılık bulunamadı.")
            db.execute("""INSERT INTO tasks(id,title,target,priority,timeout,dependency,state,created)
                       VALUES(?,?,?,?,?,?,'PENDING_APPROVAL',?)""",
                       (task, title, target, priority, timeout, dependency or None, self.clock()))
            if decision is not None:
                db.execute("INSERT INTO routing(task,decision) VALUES(?,?)",
                           (task, json.dumps(decision, ensure_ascii=False, allow_nan=False)))
            self.event(db, task, "PENDING_APPROVAL")
        return task

    def routing_receipt(self, task):
        if not TASK_ID.fullmatch(task) or not self.database.is_file():
            return None
        with closing(sqlite3.connect(self.database.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='routing'").fetchone():
                return None
            row = db.execute("SELECT decision FROM routing WHERE task=?", (task,)).fetchone()
            return json.loads(row[0]) if row else None

    def change(self, task, action):
        rules = {"approve": (("PENDING_APPROVAL",), "QUEUED"),
                 "cancel": (("PENDING_APPROVAL", "QUEUED", "RUNNING"), "CANCELLED"),
                 "retry": (("FAILED", "TIMED_OUT"), "PENDING_APPROVAL")}
        if action not in rules or not TASK_ID.fullmatch(task):
            raise ValueError("Geçersiz işlem.")
        states, changed = rules[action]
        with self.transaction() as db:
            self.expire(db)
            row = db.execute("SELECT state,attempt FROM tasks WHERE id=?", (task,)).fetchone()
            if not row or row["state"] not in states or (action == "retry" and row["attempt"] >= 3):
                raise ValueError("Görev bu işlem için uygun değil.")
            self.finalize(db, task, changed)

    def claim(self):
        with self.transaction() as db:
            self.expire(db)
            row = db.execute("""SELECT t.* FROM tasks t LEFT JOIN tasks d ON t.dependency=d.id
                WHERE t.state='QUEUED'
                AND (t.dependency IS NULL OR d.state IN ('SUCCEEDED','SIMULATED'))
                AND NOT EXISTS (SELECT 1 FROM reservations r WHERE r.resource=
                    CASE WHEN t.target='local' THEN 'local' ELSE 'simulation' END)
                ORDER BY t.priority DESC,t.created,t.rowid LIMIT 1""").fetchone()
            if row is None:
                return None
            lease = uuid4().hex
            resource = "local" if row["target"] == "local" else "simulation"
            db.execute("INSERT INTO reservations VALUES(?,?,?)", (resource, row["id"], lease))
            db.execute("""UPDATE tasks SET state='RUNNING',attempt=attempt+1,lease=?,deadline=?
                WHERE id=?""", (lease, self.clock() + row["timeout"], row["id"]))
            self.event(db, row["id"], "RUNNING")
            return row["id"], row["target"], lease

    def complete(self, task, lease, state, result):
        with self.transaction() as db:
            self.expire(db)
            row = db.execute("SELECT target FROM tasks WHERE id=? AND lease=? AND state='RUNNING'",
                             (task, lease)).fetchone()
            if row is None:
                return False
            expected = "SUCCEEDED" if row["target"] == "local" else "SIMULATED"
            if state not in ("FAILED", expected):
                raise ValueError("Geçersiz yürütme sonucu.")
            self.finalize(db, task, state, result)
            return True

    def run_next(self):
        job = self.claim()
        if job is None:
            return "Yürütülebilir onaylı görev yok."
        task, target, lease = job
        try:
            if target == "local":
                result = hashlib.sha256(b"AI-TM R16 controlled local fixture").hexdigest()
                state = "SUCCEEDED"
            else:
                result = "Gönderim simülasyonu tamamlandı."
                state = "SIMULATED"
        except Exception:
            state, result = "FAILED", "Sabit yerel işlem başarısız."
        if self.complete(task, lease, state, result):
            return state
        return "Yürütme zaman aşımına uğradı."

    def view(self):
        if not self.database.is_file():
            return [], []
        with closing(sqlite3.connect(self.database.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                return [], []
            routing = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='routing'").fetchone()
            receipt = "(SELECT decision FROM routing WHERE task=t.id)" if routing else "NULL"
            rows = db.execute(f"""SELECT {receipt} AS routing, t.id,t.title,t.target,t.priority,t.timeout,t.dependency,
                  CASE WHEN t.state='RUNNING' AND t.deadline<=? THEN 'TIMED_OUT' ELSE t.state END AS state,
                  t.attempt,t.result,d.state AS dependency_state
                  FROM tasks t LEFT JOIN tasks d ON d.id=t.dependency
                  ORDER BY t.priority DESC,t.created,t.rowid LIMIT 100""", (self.clock(),)).fetchall()
            events = db.execute("SELECT task,at,state FROM events ORDER BY seq DESC LIMIT 60").fetchall()
        return rows, events
