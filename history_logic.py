"""
history_logic.py
==================
طبقة المنطق/البيانات لتبويب "السجل والتقارير" - بدون أي اعتماد على واجهة رسومية.
تُقرأ كل الدوال هنا من نفس قاعدة بيانات SQLite التي ينشئها core/simulation.py
(StationDB -> جدول charging_log) بدون أي تعديل على هيكل الجدول.

فصل المنطق عن الواجهة (history_tab.py) مقصود: يسمح باختبار الاستعلامات
بـ pytest مباشرة بدون الحاجة لتشغيل tkinter/customtkinter.

الميزات المُغطّاة:
1. fetch_filtered_records   -> فلترة وبحث (اسم السيارة / المنفذ / فترة زمنية)
2. compute_port_utilization -> نسبة إشغال كل منفذ
3. compute_hourly_heatmap   -> خريطة حرارية لأوقات الازدحام (منفذ × ساعة)
4. compute_invoices         -> فاتورة/تكلفة تقديرية لكل سيارة
"""

import sqlite3
import datetime
import random
from typing import Optional, List, Tuple, Dict

import numpy as np


DEFAULT_PRICE_PER_KWH = 0.5  # سعر افتراضي لكل kWh (وحدة عملة عامة) - قابل للتغيير من الواجهة


# ---------------------------------------------------------------------------
# 1) فلترة وبحث
# ---------------------------------------------------------------------------
def fetch_filtered_records(
    db_path: str,
    car_name: str = "",
    port_id: Optional[int] = None,
    date_from: Optional[datetime.date] = None,
    date_to: Optional[datetime.date] = None,
) -> List[Tuple]:
    """
    يرجع سجلات الشحن المطابقة للفلاتر، الأحدث أولاً.
    كل وسيط فلتر اختياري: تركه = بدون فلترة على هذا الحقل.
    """
    query = (
        "SELECT id, car_name, port_id, energy_kwh, start_time, end_time, policy "
        "FROM charging_log WHERE 1=1"
    )
    params: list = []

    if car_name:
        query += " AND car_name LIKE ?"
        params.append(f"%{car_name}%")
    if port_id is not None:
        query += " AND port_id = ?"
        params.append(port_id)
    if date_from:
        query += " AND start_time >= ?"
        params.append(datetime.datetime.combine(date_from, datetime.time.min).timestamp())
    if date_to:
        query += " AND start_time <= ?"
        params.append(datetime.datetime.combine(date_to, datetime.time.max).timestamp())

    query += " ORDER BY start_time DESC"

    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(query, params).fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2) نسبة إشغال كل منفذ
# ---------------------------------------------------------------------------
def compute_port_utilization(db_path: str, num_ports: int) -> Dict[int, float]:
    """
    نسبة الإشغال لكل منفذ = (مجموع زمن الشحن الفعلي عليه) ÷ (مدة نافذة التشغيل الكلية) × 100
    نافذة التشغيل الكلية = من أقدم start_time إلى أحدث end_time في كل السجل
    (محسوبة على كامل البيانات وليس على الفلتر الحالي، لأنها مؤشر عام للمحطة).
    """
    result = {p: 0.0 for p in range(1, num_ports + 1)}

    conn = sqlite3.connect(db_path)
    try:
        window_start, window_end = conn.execute(
            "SELECT MIN(start_time), MAX(end_time) FROM charging_log WHERE end_time IS NOT NULL"
        ).fetchone()

        if not window_start or not window_end or window_end <= window_start:
            return result
        window = window_end - window_start

        for port_id, busy in conn.execute(
            "SELECT port_id, SUM(end_time - start_time) FROM charging_log "
            "WHERE end_time IS NOT NULL GROUP BY port_id"
        ):
            if port_id is None or int(port_id) not in result:
                continue
            result[int(port_id)] = round(min(100.0, (busy / window) * 100.0), 1)

        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3) خريطة حرارية لأوقات الازدحام
# ---------------------------------------------------------------------------
def compute_hourly_heatmap(db_path: str, num_ports: int) -> np.ndarray:
    """
    يرجع مصفوفة (num_ports × 24) = عدد جلسات الشحن التي بدأت في كل ساعة، لكل منفذ.
    """
    matrix = np.zeros((num_ports, 24), dtype=int)
    conn = sqlite3.connect(db_path)
    try:
        for port_id, start_time in conn.execute(
            "SELECT port_id, start_time FROM charging_log WHERE start_time IS NOT NULL"
        ):
            if port_id is None:
                continue
            row_idx = int(port_id) - 1  # المنافذ مرقّمة 1..num_ports، والمصفوفة مفهرسة من 0
            if row_idx < 0 or row_idx >= num_ports:
                continue
            hour = datetime.datetime.fromtimestamp(start_time).hour
            matrix[row_idx][hour] += 1
        return matrix
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4) فاتورة/تكلفة تقديرية لكل سيارة
# ---------------------------------------------------------------------------
def compute_invoices(db_path: str, price_per_kwh: float = DEFAULT_PRICE_PER_KWH) -> List[Dict]:
    """
    يجمع كل جلسات كل سيارة (نفس car_id + car_name) ويحسب التكلفة = إجمالي kWh × السعر.
    مرتبة تنازلياً حسب التكلفة.
    """
    conn = sqlite3.connect(db_path)
    try:
        invoices = []
        for car_id, car_name, sessions, total_kwh in conn.execute(
            "SELECT car_id, car_name, COUNT(*), SUM(energy_kwh) FROM charging_log "
            "GROUP BY car_id, car_name ORDER BY SUM(energy_kwh) DESC"
        ):
            total_kwh = total_kwh or 0.0
            invoices.append({
                "car_id": car_id,
                "car_name": car_name,
                "sessions": sessions,
                "total_kwh": round(total_kwh, 2),
                "cost": round(total_kwh * price_per_kwh, 2),
            })
        return invoices
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# مولّد بيانات تجريبية (للتجربة المستقلة بدون تشغيل المحاكاة الكاملة)
# ---------------------------------------------------------------------------
def generate_sample_data(db_path: str, num_ports: int = 4, num_sessions: int = 150, days_back: int = 7):
    """
    يولّد سجل شحن واقعي (مع تحيّز نحو ساعات الذروة) لتجربة الفلترة/الإشغال/الخريطة
    الحرارية/الفواتير فوراً بدون انتظار تشغيل المحاكاة الكاملة لساعات.
    """
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS charging_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            car_id INTEGER, car_name TEXT, port_id INTEGER, energy_kwh REAL,
            arrival_time REAL, start_time REAL, end_time REAL, policy TEXT, log_date TEXT
        )
    """)

    names = ["Tesla M3", "Nissan Leaf", "BMW i4", "Hyundai Ioniq", "Kia EV6",
             "Chevy Bolt", "Audi e-tron", "VW ID.4"]
    policies = ["FCFS", "SJF", "Round Robin", "Priority"]
    now = datetime.datetime.now()
    rows = []

    for _ in range(num_sessions):
        day_offset = random.randint(0, days_back - 1)
        # 60% من الجلسات تقع في ساعات الذروة (8-10 صباحاً و 17-20 مساءً)
        if random.random() < 0.6:
            hour = random.choice([8, 9, 17, 18, 19])
        else:
            hour = random.randint(0, 23)
        minute = random.randint(0, 59)

        start_dt = (now - datetime.timedelta(days=day_offset)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        energy = round(random.uniform(8, 55), 1)
        duration_min = energy * random.uniform(1.2, 2.0)
        end_dt = start_dt + datetime.timedelta(minutes=duration_min)
        wait_min = random.uniform(0, 6)
        arrival_dt = start_dt - datetime.timedelta(minutes=wait_min)

        rows.append((
            random.randint(1, 30), random.choice(names), random.randint(1, num_ports),
            energy, arrival_dt.timestamp(), start_dt.timestamp(), end_dt.timestamp(),
            random.choice(policies), start_dt.strftime('%Y-%m-%d')
        ))

    conn.executemany(
        "INSERT INTO charging_log (car_id, car_name, port_id, energy_kwh, "
        "arrival_time, start_time, end_time, policy, log_date) VALUES (?,?,?,?,?,?,?,?,?)", rows
    )
    conn.commit()
    conn.close()