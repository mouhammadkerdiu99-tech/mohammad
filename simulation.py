"""
core/simulation.py
====================
المحرك الأساسي المطور لمحاكاة محطة الشحن الذكية.
تم تزويده بأنظمة حساب مؤشرات الأداء (Metrics)، ودعم التنبيهات الفورية وقاعدة البيانات المتطورة.
"""

import threading
import multiprocessing
import queue
import time
import random
import sqlite3
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Dict, Optional

from i18n import t

class SimSpeed:
    factor = 1.0
    _lock = threading.Lock()

    @classmethod
    def set_factor(cls, f: float):
        with cls._lock:
            cls.factor = max(0.1, min(f, 10.0))

    @classmethod
    def sleep(cls, base_seconds: float):
        with cls._lock:
            f = cls.factor
        time.sleep(base_seconds / f)

class CarState(Enum):
    WAITING = "Waiting"
    CHARGING = "Charging"
    FINISHED = "Finished"

class SchedulingPolicy(Enum):
    FCFS = "FCFS"
    SJF = "SJF"
    ROUND_ROBIN = "Round Robin"
    PRIORITY = "Priority"

@dataclass
class CarJob:
    car_id: int
    name: str
    battery_level: float
    required_energy: float
    priority: int
    state: CarState = CarState.WAITING
    port_id: Optional[int] = None
    arrival_time: float = field(default_factory=time.time)
    start_time: Optional[float] = None
    end_time: Optional[float] = None

class StationDB:
    def __init__(self, db_path="station.db"):
        self.path = db_path
        self.lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with self.lock:
            with sqlite3.connect(self.path) as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS charging_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        car_id INTEGER, car_name TEXT, port_id INTEGER, energy_kwh REAL,
                        arrival_time REAL, start_time REAL, end_time REAL, policy TEXT, log_date TEXT
                    )
                """)
                # ترقية آمنة لقواعد بيانات قديمة كانت قد أُنشئت قبل إضافة هذا العمود
                existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(charging_log)")}
                if "arrival_time" not in existing_cols:
                    conn.execute("ALTER TABLE charging_log ADD COLUMN arrival_time REAL")
                if "log_date" not in existing_cols:
                    conn.execute("ALTER TABLE charging_log ADD COLUMN log_date TEXT")
                conn.commit()

    def log_session(self, car: CarJob, policy_name: str):
        current_date = time.strftime('%Y-%m-%d')
        with self.lock:
            with sqlite3.connect(self.path) as conn:
                conn.execute("""
                    INSERT INTO charging_log
                    (car_id, car_name, port_id, energy_kwh, arrival_time, start_time, end_time, policy, log_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (car.car_id, car.name, car.port_id, car.required_energy,
                      car.arrival_time, car.start_time, car.end_time, policy_name, current_date))
                conn.commit()

    def get_avg_performance_metrics(self, policy_name: Optional[str] = None):
        """
        يحسب متوسط وقت الانتظار (من لحظة دخول الطابور حتى بدء الشحن الفعلي)
        ومتوسط وقت الاستجابة الكلي (من الدخول حتى الانتهاء الكامل).
        تُستخدم لتعبئة بطاقات الأداء في تبويب الجدولة.
        """
        with self.lock:
            try:
                with sqlite3.connect(self.path) as conn:
                    query = ("SELECT arrival_time, start_time, end_time FROM charging_log "
                              "WHERE end_time IS NOT NULL AND arrival_time IS NOT NULL")
                    params: list = []
                    if policy_name:
                        query += " AND policy = ?"
                        params.append(policy_name)
                    rows = conn.execute(query, params).fetchall()
            except Exception:
                return 0.0, 0.0

        if not rows:
            return 0.0, 0.0

        waits = [s - a for a, s, e in rows if s is not None]
        turns = [e - a for a, s, e in rows if e is not None]
        avg_wait = sum(waits) / len(waits) if waits else 0.0
        avg_turn = sum(turns) / len(turns) if turns else 0.0
        return avg_wait, avg_turn

    def get_recent_logs(self, limit: int = 6):
        """يرجع آخر الجلسات المكتملة (للعرض على مخطط Gantt)، الأقدم أولاً."""
        with self.lock:
            try:
                with sqlite3.connect(self.path) as conn:
                    rows = conn.execute(
                        "SELECT id, car_name, port_id, start_time, end_time FROM charging_log "
                        "ORDER BY id DESC LIMIT ?", (limit,)
                    ).fetchall()
            except Exception:
                return []
        return list(reversed(rows))

    def get_total_energy(self) -> float:
        with self.lock:
            try:
                with sqlite3.connect(self.path) as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT SUM(energy_kwh) FROM charging_log")
                    res = cursor.fetchone()[0]
                    return float(res) if res else 0.0
            except Exception:
                return 0.0

    def get_today_cars_count(self) -> int:
        """ حساب عدد السيارات التي شُحنت اليوم بالكامل """
        current_date = time.strftime('%Y-%m-%d')
        with self.lock:
            try:
                with sqlite3.connect(self.path) as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT COUNT(*) FROM charging_log WHERE log_date = ?", (current_date,))
                    return cursor.fetchone()[0]
            except Exception:
                return 0

class ChargingStation:
    def __init__(self, num_ports=4, db: Optional[StationDB] = None):
        self.num_ports = num_ports
        self.db = db if db else StationDB()
        # المنافذ مُرقّمة من 1 إلى num_ports لتطابق ترقيم الواجهة (PORT 01..04)
        # والقيمة هي السيارة الحالية على المنفذ (أو None إن كان فارغاً)
        self.ports: Dict[int, Optional[CarJob]] = {i: None for i in range(1, num_ports + 1)}
        self.ports_lock = threading.Lock()
        self.total_energy_counter = 0.0
        self.counter_lock = threading.Lock()

    def allocate_port(self, car: CarJob) -> Optional[int]:
        with self.ports_lock:
            for port_id, occupant in self.ports.items():
                if occupant is None:
                    self.ports[port_id] = car
                    car.port_id = port_id
                    return port_id
        return None

    def release_port(self, car: CarJob):
        if car.port_id is not None:
            with self.ports_lock:
                self.ports[car.port_id] = None
            car.port_id = None

class ChargingScheduler(threading.Thread):
    def __init__(self, station: ChargingStation):
        super().__init__()
        self.daemon = True  
        self.station = station
        self.queue: List[CarJob] = []
        self.policy = SchedulingPolicy.FCFS
        self.lock = threading.Lock()
        self.condition = threading.Condition(self.lock)
        self.on_update_callback = None
        self.toast_callback = None
        self._stop_event = threading.Event()

    def set_policy(self, policy: SchedulingPolicy):
        with self.lock:
            self.policy = policy
            self._sort_queue()
            if self.toast_callback:
                self.toast_callback(t("toast.policy_changed", policy=policy.value), "info")

    def add_car(self, car: CarJob, policy: SchedulingPolicy, on_update, toast_cb=None):
        self.on_update_callback = on_update
        if toast_cb: self.toast_callback = toast_cb
        with self.lock:
            self.policy = policy
            car.state = CarState.WAITING
            car.arrival_time = time.time()
            self.queue.append(car)
            self._sort_queue()
            if self.on_update_callback:
                self.on_update_callback(car)
            if self.toast_callback:
                self.toast_callback(t("toast.car_queued", name=car.name), "info")
            self.condition.notify_all()

    def _sort_queue(self):
        if self.policy == SchedulingPolicy.SJF:
            self.queue.sort(key=lambda x: x.required_energy)
        elif self.policy == SchedulingPolicy.PRIORITY:
            self.queue.sort(key=lambda x: x.priority, reverse=True)
        elif self.policy == SchedulingPolicy.FCFS:
            self.queue.sort(key=lambda x: x.arrival_time)

    def stop(self):
        with self.lock:
            self._stop_event.set()
            self.condition.notify_all()

    def run(self):
        while not self._stop_event.is_set():
            with self.condition:
                while not self.queue and not self._stop_event.is_set():
                    self.condition.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                if not self.queue:
                    continue
                
                car = self.queue[0]
                port_id = self.station.allocate_port(car)
                
                if port_id is not None:
                    self.queue.pop(0)
                    charger = CarChargingThread(self.station, car, self.policy.value, self.on_update_callback, self.toast_callback)
                    charger.start()
            time.sleep(0.1)

class CarChargingThread(threading.Thread):
    def __init__(self, station: ChargingStation, car: CarJob, policy_name: str, on_update, toast_cb=None):
        super().__init__()
        self.station = station
        self.car = car
        self.policy_name = policy_name
        self.on_update = on_update
        self.toast_cb = toast_cb

    def run(self):
        self.car.state = CarState.CHARGING
        self.car.start_time = time.time()
        
        if self.toast_cb:
            self.toast_cb(t("toast.charge_started", name=self.car.name, port=self.car.port_id), "good")
            
        start_bat = self.car.battery_level
        steps = 20
        energy_step = self.car.required_energy / steps
        bat_step = (100.0 - start_bat) / steps
        
        for _ in range(steps):
            SimSpeed.sleep(0.12)
            self.car.battery_level = min(100.0, self.car.battery_level + bat_step)
            
            with self.station.counter_lock:
                self.station.total_energy_counter += energy_step
                
            if self.on_update:
                self.on_update(self.car)
                
        self.car.state = CarState.FINISHED
        self.car.end_time = time.time()
        
        self.station.db.log_session(self.car, self.policy_name)
        self.station.release_port(self.car)
        
        if self.toast_cb:
            self.toast_cb(t("toast.charge_done", name=self.car.name), "success")
            
        if self.on_update:
            self.on_update(self.car)

CAR_NAMES = ["Tesla M3", "Nissan Leaf", "BMW i4", "Hyundai Ioniq", "Kia EV6",
             "Chevy Bolt", "Audi e-tron", "VW ID.4", "Ford Mach-E", "Rivian R1T"]

def generate_random_car(car_id: int) -> CarJob:
    return CarJob(
        car_id=car_id,
        name=f"{random.choice(CAR_NAMES)} #{car_id}",
        battery_level=random.uniform(5, 40),
        required_energy=round(random.uniform(10, 60), 1),
        priority=random.randint(1, 3),
    )

def system_monitor_process(out_queue: multiprocessing.Queue, stop_event):
    import psutil
    while not stop_event.is_set():
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory().percent
        out_queue.put((cpu, mem))