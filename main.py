"""
main.py - النسخة المحدثة مع المحاكاة البصرية التفاعلية وإشارات المرور
======================================================
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import multiprocessing
import queue
import time
import random
import sqlite3

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import customtkinter as ctk  

from core.simulation import (
    ChargingStation, StationDB, CarJob, CarState, SchedulingPolicy,
    ChargingScheduler, CarChargingThread, SimSpeed,
    generate_random_car, system_monitor_process
)
from history_tab import HistoryReportsTab
from i18n import t, LANG

THEMES = {
    "dark": {
        "bg": "#08090f",        
        "panel": "#101424",     
        "fg": "#e2e8f0",        
        "accent": "#00f2fe",     
        "good": "#00e676",       
        "warn": "#ffb300",       
        "bad": "#ff3d00",        
        "grid": "#1d243d",
        "road": "#161925",
        "car_body": "#2a314d",
        "lane_line": "#ffb300",
        "pulse_a": "#00f2fe",
        "pulse_b": "#00e676"
    },
    "light": {
        "bg": "#f8fafc",
        "panel": "#ffffff",
        "fg": "#0f172a",
        "accent": "#0284c7",
        "good": "#16a34a",
        "warn": "#d97706",
        "bad": "#dc2626",
        "grid": "#cbd5e1",
        "road": "#cbd5e1",
        "car_body": "#94a3b8",
        "lane_line": "#ffffff",
        "pulse_a": "#0284c7",
        "pulse_b": "#16a34a"
    }
}

class MainApplication(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        self.current_theme = "dark"
        ctk.set_appearance_mode(self.current_theme)

        self._i18n_widgets = []
        self._tab_keys = []
        self.current_language = LANG.current_language

        self.title(t("app.title"))
        self.geometry("1350x850")
        
        self.station_db = StationDB()
        self.station = ChargingStation(num_ports=4, db=self.station_db)
        self.scheduler = ChargingScheduler(self.station)
        
        self.scheduler.toast_callback = self.show_toast
        
        self.res_a_lock = threading.Lock()
        self.res_b_lock = threading.Lock()
        self.race_counter = 0
        
        # القنوات ومراقبة النظام
        self.monitor_queue = multiprocessing.Queue()
        self.monitor_stop_event = multiprocessing.Event()
        self.monitor_process = multiprocessing.Process(
            target=system_monitor_process,
            args=(self.monitor_queue, self.monitor_stop_event)
        )
        self.monitor_process.start()
        
        # متغيرات حركات الـ Canvas
        self.canvas_cars = {}
        self.sema_visual_cars = {}
        self.race_visual_cars = {}
        self.dl_visual_cars = []
        
        self._build_main_ui()

        LANG.subscribe(self._refresh_language)
        
        self.scheduler.start()
        self._update_ui_loop()
        self._update_metrics_charts()
        self._animation_tick()
        
    def _reg(self, widget, key, **fmt):
        self._i18n_widgets.append((widget, key, fmt))
        widget.configure(text=t(key, **fmt))
        return widget

    def _build_main_ui(self):
        self.top_bar = ctk.CTkFrame(self, height=60, corner_radius=0, fg_color=THEMES[self.current_theme]["panel"])
        self.top_bar.pack(fill="x", side="top")

        lbl_logo = self._reg(ctk.CTkLabel(self.top_bar, font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"), text_color=THEMES[self.current_theme]["accent"]), "topbar.logo")
        lbl_logo.pack(side="left", padx=20)

        lbl_speed = self._reg(ctk.CTkLabel(self.top_bar, font=ctk.CTkFont(size=12)), "topbar.sim_speed")
        lbl_speed.pack(side="left", padx=(30, 5))

        self.slider_speed = ctk.CTkSlider(self.top_bar, from_=0.2, to=5.0, width=150, command=self._on_speed_change)
        self.slider_speed.set(SimSpeed.factor)
        self.slider_speed.pack(side="left", padx=5)

        self.lbl_speed_val = ctk.CTkLabel(self.top_bar, text=f"{SimSpeed.factor:.1f}x", font=ctk.CTkFont(weight="bold"))
        self.lbl_speed_val.pack(side="left", padx=5)

        self.btn_theme = self._reg(ctk.CTkButton(self.top_bar, width=100, corner_radius=8, fg_color="#1d243d", hover_color="#2a314d", command=self._toggle_theme), "topbar.toggle_theme")
        self.btn_theme.pack(side="right", padx=20)

        self._lang_labels = {"ar": "العربية", "en": "English"}
        self._lang_codes = {v: k for k, v in self._lang_labels.items()}
        self.opt_language = ctk.CTkOptionMenu(self.top_bar, values=list(self._lang_labels.values()), width=110, command=self._on_language_change)
        self.opt_language.set(self._lang_labels.get(self.current_language, "العربية"))
        self.opt_language.pack(side="right", padx=(0, 10))
        
        self.tab_panel = ctk.CTkTabview(self, segmented_button_fg_color=THEMES[self.current_theme]["panel"], segmented_button_selected_color=THEMES[self.current_theme]["accent"], corner_radius=12)
        self.tab_panel.pack(fill="both", expand=True, padx=15, pady=15)
        
        def _add_tab(key):
            name = t(key)
            tab = self.tab_panel.add(name)
            self._tab_keys.append([key, name])
            return tab

        self.tab_dash  = _add_tab("tabs.dashboard")
        self.tab_view  = _add_tab("tabs.station")
        self.tab_sync  = _add_tab("tabs.sync")
        self.tab_race  = _add_tab("tabs.race")
        self.tab_dl    = _add_tab("tabs.deadlock")
        self.tab_sched = _add_tab("tabs.scheduling")
        self.tab_hist  = _add_tab("tabs.history")
        
        self._create_dashboard_tab()
        self._create_station_view_tab()
        self._create_sync_lab_tab()
        self._create_race_tab()
        self._create_deadlock_tab()
        self._create_scheduling_tab()
        self._create_history_tab()
        
        self.toast_frame = ctk.CTkFrame(self, height=40, corner_radius=0, fg_color="transparent")
        self.toast_frame.pack(fill="x", side="bottom", padx=15, pady=(0, 5))
        self.lbl_toast = tk.Label(self.toast_frame, text=t("toast.system_stable"), bg=THEMES[self.current_theme]["bg"], fg=THEMES[self.current_theme]["good"], font=("Segoe UI", 11, "bold"))
        self.lbl_toast.pack(fill="both", expand=True)

    def show_toast(self, text, status_type="good"):
        color = THEMES[self.current_theme].get(status_type, THEMES[self.current_theme]["good"])
        if status_type == "success": color = THEMES[self.current_theme]["good"]
        self.lbl_toast.config(text=text, fg=color)

    def _confirm_delete_all_data(self):
        confirmed = messagebox.askyesno(title="⚠  Reset System", message="Are you sure you want to DELETE ALL charging data?\n\nThis action cannot be undone.", icon="warning")
        if confirmed:
            self._delete_all_data()

    def _delete_all_data(self):
        try:
            conn = sqlite3.connect("station.db")
            conn.execute("DELETE FROM charging_log")
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Error", f"Failed to delete data:\n{e}")
            return

        self.station.total_energy_counter = 0.0
        self.val_served.configure(text="0")
        self.val_energy.configure(text="0.0 kWh")

        try: self.history_view.refresh_all()
        except Exception: pass
        self.show_toast("✅  All data deleted and system reset.", "good")

    def _on_speed_change(self, val):
        f = float(val)
        SimSpeed.set_factor(f)
        self.lbl_speed_val.configure(text=f"{f:.1f}x")

    def _toggle_theme(self):
        self.current_theme = "light" if self.current_theme == "dark" else "dark"
        ctk.set_appearance_mode(self.current_theme)
        self.top_bar.configure(fg_color=THEMES[self.current_theme]["panel"])
        self.lbl_toast.config(bg=THEMES[self.current_theme]["bg"])
        self._refresh_canvas_environment()
        self.show_toast(t("toast.theme_reset"), "good")

    def _on_language_change(self, choice):
        lang = self._lang_codes.get(choice, "ar")
        self.current_language = lang
        LANG.set_language(lang)

    def _refresh_language(self):
        self.current_language = LANG.current_language
        self.title(t("app.title"))
        for widget, key, fmt in self._i18n_widgets:
            try: widget.configure(text=t(key, **fmt))
            except Exception: pass

        current_name = self.tab_panel.get()
        new_current_name = None
        for entry in self._tab_keys:
            key, old_name = entry
            new_name = t(key)
            if old_name == current_name:
                new_current_name = new_name
            if new_name != old_name:
                try:
                    self.tab_panel.rename(old_name, new_name)
                    entry[1] = new_name
                except Exception: pass

        if new_current_name is not None:
            try: self.tab_panel.set(new_current_name)
            except Exception: pass

        self.canvas_cars.clear()
        self._refresh_canvas_environment()
        self._init_race_visual()
        self._init_dl_visual()
        self.show_toast(t("toast.system_stable"), "good")

    # =========================================================================
    # 1) DASHBOARD TAB
    # =========================================================================
    def _create_dashboard_tab(self):
        self.tab_dash.grid_columnconfigure((0, 1, 2, 3), weight=1)
        self.tab_dash.grid_rowconfigure(0, weight=0)  
        self.tab_dash.grid_rowconfigure(1, weight=1)  
        
        self.card_served = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=10)
        self.card_served.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        self._reg(ctk.CTkLabel(self.card_served, font=ctk.CTkFont(size=12, weight="bold")), "dashboard.served").pack(pady=(10,0))
        self.val_served = ctk.CTkLabel(self.card_served, text="0", font=ctk.CTkFont(size=24, weight="bold"), text_color=THEMES[self.current_theme]["good"])
        self.val_served.pack(pady=5)
        
        self.card_queue = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=10)
        self.card_queue.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")
        self._reg(ctk.CTkLabel(self.card_queue, font=ctk.CTkFont(size=12, weight="bold")), "dashboard.queue").pack(pady=(10,0))
        self.val_queue = ctk.CTkLabel(self.card_queue, text="0", font=ctk.CTkFont(size=24, weight="bold"), text_color=THEMES[self.current_theme]["warn"])
        self.val_queue.pack(pady=5)

        self.card_energy = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=10)
        self.card_energy.grid(row=0, column=2, padx=10, pady=10, sticky="nsew")
        self._reg(ctk.CTkLabel(self.card_energy, font=ctk.CTkFont(size=12, weight="bold")), "dashboard.energy_total").pack(pady=(10,0))
        self.val_energy = ctk.CTkLabel(self.card_energy, text="0.0 kWh", font=ctk.CTkFont(size=20, weight="bold"), text_color=THEMES[self.current_theme]["accent"])
        self.val_energy.pack(pady=5)

        self.card_charging = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=10)
        self.card_charging.grid(row=0, column=3, padx=10, pady=10, sticky="nsew")
        self._reg(ctk.CTkLabel(self.card_charging, font=ctk.CTkFont(size=12, weight="bold")), "dashboard.charging_now").pack(pady=(10,0))
        self.val_charging = ctk.CTkLabel(self.card_charging, text="0", font=ctk.CTkFont(size=24, weight="bold"), text_color="#ff00ff")
        self.val_charging.pack(pady=5)

        self.tab_dash.grid_rowconfigure(2, weight=0)
        reset_frame = ctk.CTkFrame(self.tab_dash, fg_color="transparent")
        reset_frame.grid(row=2, column=0, columnspan=4, padx=10, pady=(0, 10), sticky="ew")
        self.btn_reset_data = ctk.CTkButton(
            reset_frame, text="🗑  Reset System / Delete All Data",
            fg_color=THEMES[self.current_theme]["bad"], hover_color="#b71c1c", text_color="#ffffff",
            corner_radius=10, font=ctk.CTkFont(size=13, weight="bold"), command=self._confirm_delete_all_data
        )
        self.btn_reset_data.pack(side="right", padx=10)

        p1 = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        p1.grid(row=1, column=0, columnspan=2, padx=10, pady=10, sticky="nsew")
        
        self.fig_sys = Figure(figsize=(5, 3.5), dpi=100, facecolor=THEMES[self.current_theme]["panel"])
        self.ax_cpu = self.fig_sys.add_subplot(211)
        self.ax_ram = self.fig_sys.add_subplot(212)
        self.fig_sys.tight_layout()
        
        self.canvas_sys = FigureCanvasTkAgg(self.fig_sys, master=p1)
        self.canvas_sys.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)
        
        p2 = ctk.CTkFrame(self.tab_dash, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        p2.grid(row=1, column=2, columnspan=2, padx=10, pady=10, sticky="nsew")
        
        self.fig_stat = Figure(figsize=(5, 3.5), dpi=100, facecolor=THEMES[self.current_theme]["panel"])
        self.ax_energy = self.fig_stat.add_subplot(111)
        self.fig_stat.tight_layout()
        
        self.canvas_stat = FigureCanvasTkAgg(self.fig_stat, master=p2)
        self.canvas_stat.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

    # =========================================================================
    # 2) STATION VIEW TAB
    # =========================================================================
    def _create_station_view_tab(self):
        self.tab_view.grid_columnconfigure(0, weight=1, minsize=300)
        self.tab_view.grid_columnconfigure(1, weight=3)
        self.tab_view.grid_rowconfigure(0, weight=1)

        self._simulation_running = False

        sidebar = ctk.CTkFrame(self.tab_view, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        sidebar.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        
        lbl_ops = self._reg(ctk.CTkLabel(sidebar, font=ctk.CTkFont(size=14, weight="bold")), "station.ops_title")
        lbl_ops.pack(pady=(15, 5))

        btn_add = self._reg(ctk.CTkButton(sidebar, fg_color=THEMES[self.current_theme]["accent"], text_color="#000" if self.current_theme=="dark" else "#fff", corner_radius=8, command=self._spawn_single_car), "station.btn_add")
        btn_add.pack(pady=5, padx=20, fill="x")

        btn_add_5 = self._reg(ctk.CTkButton(sidebar, fg_color=THEMES[self.current_theme]["good"], text_color="#000", corner_radius=8, command=self._spawn_burst_cars), "station.btn_burst")
        btn_add_5.pack(pady=5, padx=20, fill="x")

        lbl_timer = self._reg(ctk.CTkLabel(sidebar, font=ctk.CTkFont(size=12, weight="bold")), "station.charge_time_label")
        lbl_timer.pack(pady=(15, 2))

        self.charge_time_var = tk.IntVar(value=5)
        self.slider_charge_time = ctk.CTkSlider(sidebar, from_=2, to=15, number_of_steps=13, variable=self.charge_time_var, command=self._on_charge_time_change)
        self.slider_charge_time.pack(pady=2, padx=20, fill="x")

        self.lbl_charge_time_val = ctk.CTkLabel(sidebar, text=t("station.charge_time_val", seconds=self.charge_time_var.get()), font=ctk.CTkFont(size=12, weight="bold"), text_color=THEMES[self.current_theme]["accent"])
        self.lbl_charge_time_val.pack(pady=(0, 10))

        self.lbl_queue_visual = ctk.CTkLabel(sidebar, text=t("station.queue_count", count=0), font=ctk.CTkFont(size=13, weight="bold"), text_color=THEMES[self.current_theme]["warn"])
        self.lbl_queue_visual.pack(pady=3)

        lbl_logs = self._reg(ctk.CTkLabel(sidebar, font=ctk.CTkFont(size=11)), "station.logs_label")
        lbl_logs.pack(anchor="w", padx=20, pady=(8, 0))
        self.txt_station_logs = ctk.CTkTextbox(sidebar, height=250, font=ctk.CTkFont(family="Consolas", size=11))
        self.txt_station_logs.pack(pady=5, padx=15, fill="both", expand=True)
        
        visual_panel = ctk.CTkFrame(self.tab_view, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        visual_panel.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")
        
        self.canvas = tk.Canvas(visual_panel, bg=THEMES[self.current_theme]["bg"], highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=10, pady=10)
        
        self._refresh_canvas_environment()

    def _on_charge_time_change(self, val):
        self.lbl_charge_time_val.configure(text=t("station.charge_time_val", seconds=int(float(val))))

    def _refresh_canvas_environment(self):
        self.canvas.delete("all")
        self.canvas.configure(bg=THEMES[self.current_theme]["bg"])
        
        # الطابور المشترك
        self.canvas.create_rectangle(20, 230, 360, 310, fill="#1e293b" if self.current_theme=="dark" else "#cbd5e1", outline="#2d3748", width=1)
        self.canvas.create_text(150, 215, text=t("station.queue_header"), fill=THEMES[self.current_theme]["warn"], font=("Segoe UI", 9, "bold"))
        
        # الكازيات والمسارات مع إشارات المرور الخاصة بكل مسار
        for i in range(1, 5):
            y_lane = 30 + (i - 1) * 135
            
            # خط المسار
            self.canvas.create_rectangle(360, y_lane + 25, 520, y_lane + 75, fill="#1a1f2c" if self.current_theme=="dark" else "#e2e8f0", outline="")
            
            # إشارة المرور الفردية للمسار
            self.canvas.create_rectangle(365, y_lane + 5, 385, y_lane + 45, fill="#1a1a2e", outline="#444", tags=f"lane_tl_bg_{i}")
            self.canvas.create_oval(368, y_lane + 8, 382, y_lane + 22, fill="#3d0014", tags=f"lane_tl_red_{i}")
            self.canvas.create_oval(368, y_lane + 26, 382, y_lane + 40, fill="#00e676", tags=f"lane_tl_green_{i}")

            # منصة الشحن
            self.canvas.create_rectangle(520, y_lane, 670, y_lane + 95, fill=THEMES[self.current_theme]["panel"], outline=THEMES[self.current_theme]["grid"], width=2, tags=f"port_box_{i}")
            
            self.canvas.create_text(595, y_lane + 30, text=t("station.port_label", port=i), fill=THEMES[self.current_theme]["accent"], font=("Segoe UI", 11, "bold"))
            self.canvas.create_text(595, y_lane + 65, text=t("station.port_free"), fill=THEMES[self.current_theme]["good"], font=("Segoe UI", 10), tags=f"port_txt_{i}")

    def _spawn_single_car(self):
        car_id = random.randint(1000, 9999)
        job = generate_random_car(car_id)
        
        self.scheduler.add_car(job, policy=self.scheduler.policy, on_update=None)
        self._log_station_msg(t("log.car_arrived", name=job.name, car_id=job.car_id))
        
        x_spawn = -50
        y_spawn = 245
        
        c_rect = self.canvas.create_rectangle(x_spawn, y_spawn, x_spawn + 65, y_spawn + 40, fill="#2a314d", outline=THEMES[self.current_theme]["warn"], width=2, tags=f"car_shape_{job.car_id}")
        c_text = self.canvas.create_text(x_spawn + 32, y_spawn + 20, text=f"{job.name[:5]}", fill="#fff", font=("Consolas", 9, "bold"), tags=f"car_txt_{job.car_id}")
        
        self.canvas_cars[job.car_id] = {
            "rect": c_rect, 
            "text": c_text, 
            "current_x": x_spawn, 
            "y": y_spawn,
            "status": "waiting", 
            "assigned_port": None,
            "charge_start_time": None,
            "battery_level": job.battery_level
        }

    def _spawn_burst_cars(self):
        for _ in range(5):
            self._spawn_single_car()

    def _animation_tick(self):
        # -- 1. تحريك سيارات الشحن --
        waiting_positions = {}
        for cid, d in self.canvas_cars.items():
            if d["status"] == "waiting":
                waiting_positions[cid] = len(waiting_positions)

        for car_id in list(self.canvas_cars.keys()):
            c_data = self.canvas_cars.get(car_id)
            if c_data is not None:
                self._advance_car(car_id, c_data, waiting_positions)

        # تحديث إشارات المرور للمسارات
        for i in range(1, 5):
            is_occupied = False
            for d in self.canvas_cars.values():
                if d["assigned_port"] == i and d["status"] in ["moving", "charging"]:
                    is_occupied = True
                    break
            
            if is_occupied:
                self.canvas.itemconfig(f"lane_tl_red_{i}", fill="#ff1744")
                self.canvas.itemconfig(f"lane_tl_green_{i}", fill="#003614")
            else:
                self.canvas.itemconfig(f"lane_tl_red_{i}", fill="#3d0014")
                self.canvas.itemconfig(f"lane_tl_green_{i}", fill="#00e676")

        # -- 2. تحريك سيارات الـ Semaphore --
        self._sema_animation_tick()
        
        # -- 3. تحريك سيارات الـ Race Condition --
        self._race_animation_tick()
        
        # -- 4. تحريك سيارات الـ Deadlock --
        self._dl_animation_tick()

        self.after(int(30 / SimSpeed.factor), self._animation_tick)

    def _advance_car(self, car_id, c_data, waiting_positions):
        if c_data["status"] == "waiting":
            try:
                for p_id, p_job in self.station.ports.items():
                    if p_job and p_job.car_id == car_id:
                        c_data["status"] = "moving"
                        c_data["assigned_port"] = p_id
                        break
            except Exception: pass

        if c_data["status"] == "waiting":
            idx = waiting_positions.get(car_id, 0)
            target_stop_x = 280 - (idx * 75)
            if c_data["current_x"] < target_stop_x:
                c_data["current_x"] += 6
                self.canvas.move(c_data["rect"], 6, 0)
                self.canvas.move(c_data["text"], 6, 0)

        elif c_data["status"] == "moving":
            port_index = c_data["assigned_port"] - 1
            target_y = 30 + port_index * 135 + 25
            target_x = 540  
            
            dx = target_x - c_data["current_x"]
            dy = target_y - c_data["y"]
            
            if abs(dx) > 5 or abs(dy) > 5:
                step_x = 8 if dx > 0 else -8
                step_y = 6 if dy > 0 else -6
                if abs(dx) < 8: step_x = dx
                if abs(dy) < 6: step_y = dy
                
                c_data["current_x"] += step_x
                c_data["y"] += step_y
                self.canvas.move(c_data["rect"], step_x, step_y)
                self.canvas.move(c_data["text"], step_x, step_y)
            else:
                c_data["status"] = "charging"
                c_data["charge_start_time"] = time.time()
                self.canvas.itemconfig(c_data["rect"], outline=THEMES[self.current_theme]["accent"], fill="#1e293b")
                self._log_station_msg(t("log.car_settled", car_id=car_id))

        elif c_data["status"] == "charging":
            p_id = c_data["assigned_port"]
            elapsed = time.time() - c_data["charge_start_time"]
            user_set_duration = self.charge_time_var.get()
            
            prog = min(1.0, elapsed / (user_set_duration / SimSpeed.factor if SimSpeed.factor else 1))
            current_bat = min(100, int(c_data["battery_level"] + prog * (100 - c_data["battery_level"])))
            self.canvas.itemconfig(f"port_txt_{p_id}", text=t("station.port_charging", battery=current_bat), fill=THEMES[self.current_theme]["warn"])

            if elapsed >= (user_set_duration / SimSpeed.factor):
                c_data["status"] = "leaving"
                self.canvas.itemconfig(c_data["rect"], outline=THEMES[self.current_theme]["good"])
                self.canvas.itemconfig(f"port_txt_{p_id}", text=t("station.port_done"), fill=THEMES[self.current_theme]["good"])
                self._log_station_msg(t("log.car_left", car_id=car_id, seconds=user_set_duration))

        elif c_data["status"] == "leaving":
            if c_data["current_x"] < 950:
                c_data["current_x"] += 10
                self.canvas.move(c_data["rect"], 10, 0)
                self.canvas.move(c_data["text"], 10, 0)
            else:
                self.canvas.delete(c_data["rect"])
                self.canvas.delete(c_data["text"])
                if car_id in self.canvas_cars:
                    del self.canvas_cars[car_id]

    def _log_station_msg(self, msg):
        self.txt_station_logs.insert("end", f"[*] {msg}\n")
        self.txt_station_logs.see("end")

    # =========================================================================
    # 4) SYNCHRONIZATION LAB (SEMAPHORE - PARKING LOT)
    # =========================================================================
    def _create_sync_lab_tab(self):
        self.tab_sync.grid_columnconfigure(0, weight=1)
        self.tab_sync.grid_columnconfigure(1, weight=2)
        self.tab_sync.grid_rowconfigure(0, weight=1)
        self._sema_running = False

        ctrl = ctk.CTkFrame(self.tab_sync, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        ctrl.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        
        lbl = self._reg(ctk.CTkLabel(ctrl, font=ctk.CTkFont(size=14, weight="bold")), "sync.title")
        lbl.pack(pady=15)

        sema_btn_frame = ctk.CTkFrame(ctrl, fg_color="transparent")
        sema_btn_frame.pack(fill="x", padx=15, pady=5)

        self.btn_run_sema = ctk.CTkButton(
            sema_btn_frame, text="▶  Start Simulation", fg_color="#1b5e20", hover_color="#2e7d32", text_color="#fff",
            corner_radius=8, font=ctk.CTkFont(size=12, weight="bold"), command=self._start_sema_sim
        )
        self.btn_run_sema.pack(side="left", expand=True, fill="x", padx=(0, 3))

        self.btn_stop_sema = ctk.CTkButton(
            sema_btn_frame, text="⏹  Stop", fg_color="#b71c1c", hover_color="#d32f2f", text_color="#fff",
            corner_radius=8, font=ctk.CTkFont(size=12, weight="bold"), command=self._stop_sema_sim, state="disabled"
        )
        self.btn_stop_sema.pack(side="left", expand=True, fill="x", padx=(3, 0))

        self.lbl_sync_status = self._reg(ctk.CTkLabel(ctrl, font=ctk.CTkFont(size=12, weight="bold"), text_color=THEMES[self.current_theme]["good"]), "sync.status_empty")
        self.lbl_sync_status.pack(pady=10)

        # Parking Lot Canvas
        ctk.CTkLabel(ctrl, text="Parking Lot Simulation (Max 2)", font=ctk.CTkFont(size=11, weight="bold")).pack(pady=(10, 2))
        self.sema_canvas = tk.Canvas(ctrl, height=180, bg=THEMES[self.current_theme]["bg"], highlightthickness=0)
        self.sema_canvas.pack(fill="x", padx=15, pady=5)
        self._init_sema_visual()

        disp = ctk.CTkFrame(self.tab_sync, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        disp.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        ctk.CTkLabel(disp, text="📋  Semaphore Activity Log", font=ctk.CTkFont(size=12, weight="bold")).pack(pady=(10, 0))
        self.txt_sync_logs = ctk.CTkTextbox(disp, font=ctk.CTkFont(family="Consolas", size=11))
        self.txt_sync_logs.pack(fill="both", expand=True, padx=15, pady=10)

    def _init_sema_visual(self):
        c = self.sema_canvas
        c.delete("all")
        c.create_rectangle(150, 20, 250, 160, fill="#1e293b", outline=THEMES[self.current_theme]["grid"])
        c.create_rectangle(160, 30, 240, 80, fill="#0f172a", outline=THEMES[self.current_theme]["good"], dash=(4,2), tags="spot_1")
        c.create_rectangle(160, 100, 240, 150, fill="#0f172a", outline=THEMES[self.current_theme]["good"], dash=(4,2), tags="spot_2")
        c.create_line(150, 20, 150, 160, fill=THEMES[self.current_theme]["bad"], width=3, tags="gate")
        
        self.sema_visual_cars = {}

    def _sema_animation_tick(self):
        if not hasattr(self, 'sema_visual_cars'): return
        c = self.sema_canvas
        wait_q = 0
        inside_spots = [False, False]

        # تحديث الأماكن المشغولة
        for car in self.sema_visual_cars.values():
            if car['state'] == 'inside' and car.get('spot') is not None:
                inside_spots[car['spot']] = True

        gate_open = sum(inside_spots) < 2

        c.itemconfig("gate", fill=THEMES[self.current_theme]["good"] if gate_open else THEMES[self.current_theme]["bad"])

        for cid, car in self.sema_visual_cars.items():
            if not car['drawn']:
                car['rect'] = c.create_rectangle(car['x'], car['y'], car['x']+40, car['y']+25, fill=car['color'], outline="#fff")
                car['text'] = c.create_text(car['x']+20, car['y']+12, text=str(cid), fill="#fff", font=("Consolas", 10, "bold"))
                car['drawn'] = True

            target_x, target_y = car['x'], car['y']

            if car['state'] == 'waiting':
                target_x = 100 - (wait_q * 50)
                target_y = 90
                wait_q += 1
            elif car['state'] == 'inside':
                if 'spot' not in car:
                    car['spot'] = 0 if not inside_spots[0] else 1
                    inside_spots[car['spot']] = True
                target_x = 180
                target_y = 45 if car['spot'] == 0 else 115
            elif car['state'] == 'done':
                target_x = 400
                target_y = 45 if car.get('spot') == 0 else 115

            dx = target_x - car['x']
            dy = target_y - car['y']

            if abs(dx) > 2 or abs(dy) > 2:
                sx = 4 if dx > 0 else -4 if dx < 0 else 0
                sy = 4 if dy > 0 else -4 if dy < 0 else 0
                if abs(dx) < 4: sx = dx
                if abs(dy) < 4: sy = dy
                car['x'] += sx
                car['y'] += sy
                c.move(car['rect'], sx, sy)
                c.move(car['text'], sx, sy)

    def _start_sema_sim(self):
        self._sema_running = True
        self.btn_run_sema.configure(state="disabled")
        self.btn_stop_sema.configure(state="normal")
        self._init_sema_visual()
        threading.Thread(target=self._start_semaphore_experiment, daemon=True).start()

    def _stop_sema_sim(self):
        self._sema_running = False
        self.btn_run_sema.configure(state="normal")
        self.btn_stop_sema.configure(state="disabled")
        self.lbl_sync_status.configure(text="⏹  Stopped", text_color=THEMES[self.current_theme]["warn"])

    def _start_semaphore_experiment(self):
        self.txt_sync_logs.delete("1.0", "end")
        sema = threading.Semaphore(2)
        colors = ["#ff1744", "#ff9100", "#00e676", "#2196f3", "#e040fb"]

        def sema_worker(car_index):
            if not self._sema_running: return
            self.txt_sync_logs.insert("end", t("sync.log_waiting", index=car_index))
            
            self.sema_visual_cars[car_index] = {'state': 'waiting', 'x': -50, 'y': 90, 'drawn': False, 'color': colors[car_index-1]}
            
            with sema:
                if not self._sema_running: return
                self.lbl_sync_status.configure(text=f"🚗 Car {car_index} Entered", text_color=THEMES[self.current_theme]["bad"])
                self.txt_sync_logs.insert("end", t("sync.log_entered", index=car_index))
                
                self.sema_visual_cars[car_index]['state'] = 'inside'
                
                time.sleep(2.0 / SimSpeed.factor)
                self.lbl_sync_status.configure(text=t("sync.status_empty"), text_color=THEMES[self.current_theme]["good"])
                self.txt_sync_logs.insert("end", t("sync.log_left", index=car_index))
                
                self.sema_visual_cars[car_index]['state'] = 'done'

        threads = []
        for i in range(1, 6):
            if not self._sema_running: break
            th = threading.Thread(target=sema_worker, args=(i,))
            threads.append(th)
            th.start()
            time.sleep(0.4 / SimSpeed.factor)

        for th in threads: th.join()
        if self._sema_running:
            self._sema_running = False
            self.btn_run_sema.configure(state="normal")
            self.btn_stop_sema.configure(state="disabled")

    # =========================================================================
    # 5) RACE CONDITION LAB
    # =========================================================================
    def _create_race_tab(self):
        self.tab_race.grid_columnconfigure((0, 1), weight=1)
        self.tab_race.grid_rowconfigure(0, weight=1)
        self._race_running = False

        p1 = ctk.CTkFrame(self.tab_race, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        p1.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")

        lbl = self._reg(ctk.CTkLabel(p1, font=ctk.CTkFont(size=14, weight="bold")), "race.title")
        lbl.pack(pady=15)

        race_ctrl_frame = ctk.CTkFrame(p1, fg_color="transparent")
        race_ctrl_frame.pack(fill="x", padx=15, pady=5)

        self.btn_run_race_no_lock = ctk.CTkButton(
            race_ctrl_frame, text="⚡  Run WITHOUT Lock (Collision)", fg_color=THEMES[self.current_theme]["bad"], text_color="#fff",
            corner_radius=8, font=ctk.CTkFont(size=11, weight="bold"), command=self._start_race_no_lock
        )
        self.btn_run_race_no_lock.pack(fill="x", pady=4)

        self.btn_run_race_with_lock = ctk.CTkButton(
            race_ctrl_frame, text="🔒  Run WITH Lock (Safe)", fg_color=THEMES[self.current_theme]["good"], text_color="#000",
            corner_radius=8, font=ctk.CTkFont(size=11, weight="bold"), command=self._start_race_with_lock
        )
        self.btn_run_race_with_lock.pack(fill="x", pady=4)

        self.btn_stop_race = ctk.CTkButton(
            race_ctrl_frame, text="⏹  Stop / Reset", fg_color="#37474f", hover_color="#546e7a", text_color="#fff",
            corner_radius=8, font=ctk.CTkFont(size=11, weight="bold"), command=self._stop_race
        )
        self.btn_stop_race.pack(fill="x", pady=4)

        self.lbl_race_status = ctk.CTkLabel(p1, text="⬜  Idle", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEMES[self.current_theme]["warn"])
        self.lbl_race_status.pack(pady=8)

        ctk.CTkLabel(p1, text="Shared Counter Database", font=ctk.CTkFont(size=10)).pack(pady=(10, 2))
        self.race_canvas = tk.Canvas(p1, height=120, bg=THEMES[self.current_theme]["bg"], highlightthickness=0)
        self.race_canvas.pack(fill="x", padx=15, pady=5)
        self._init_race_visual()

        p2 = ctk.CTkFrame(self.tab_race, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        p2.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        ctk.CTkLabel(p2, text="📋  Race Condition Log", font=ctk.CTkFont(size=12, weight="bold")).pack(pady=(10, 0))
        self.txt_race_logs = ctk.CTkTextbox(p2, font=ctk.CTkFont(family="Consolas", size=11))
        self.txt_race_logs.pack(fill="both", expand=True, padx=15, pady=10)

    def _init_race_visual(self):
        c = self.race_canvas
        c.delete("all")
        # Database Node
        c.create_rectangle(220, 20, 320, 100, fill="#1e293b", outline=THEMES[self.current_theme]["accent"], width=2)
        self.race_val_txt = c.create_text(270, 60, text="0", fill="#fff", font=("Consolas", 24, "bold"))
        self.race_visual_cars = {}
        self.race_visual_val = 0

    def _race_animation_tick(self):
        c = self.race_canvas
        for cid, car in self.race_visual_cars.items():
            if not car['drawn']:
                car['rect'] = c.create_rectangle(car['x'], car['y'], car['x']+30, car['y']+20, fill=car['color'], outline="")
                car['lbl'] = c.create_text(car['x']+15, car['y']+10, text=cid, fill="#fff", font=("Consolas", 9, "bold"))
                car['val_lbl'] = c.create_text(car['x']+15, car['y']-10, text="", fill=THEMES[self.current_theme]["warn"], font=("Consolas", 9))
                car['drawn'] = True

            tx, ty = car['x'], car['y']
            if car['state'] == 'goto_db':
                tx, ty = 190, 60
            elif car['state'] == 'return':
                tx, ty = car['start_x'], car['start_y']

            dx, dy = tx - car['x'], ty - car['y']
            if abs(dx) > 2 or abs(dy) > 2:
                sx = 5 if dx > 0 else -5 if dx < 0 else 0
                sy = 5 if dy > 0 else -5 if dy < 0 else 0
                if abs(dx) < 5: sx = dx
                if abs(dy) < 5: sy = dy
                car['x'] += sx
                car['y'] += sy
                c.move(car['rect'], sx, sy)
                c.move(car['lbl'], sx, sy)
                c.move(car['val_lbl'], sx, sy)
            
            c.itemconfig(car['val_lbl'], text=car['carrying_val'])

        if hasattr(self, 'race_val_txt'):
            c.itemconfig(self.race_val_txt, text=str(self.race_visual_val))

    def _start_race_no_lock(self):
        self._race_running = True
        self.lbl_race_status.configure(text="🔴  Collision / Overwrite (No Lock)", text_color=THEMES[self.current_theme]["bad"])
        threading.Thread(target=self._run_race_experiment_visual, args=(False,), daemon=True).start()

    def _start_race_with_lock(self):
        self._race_running = True
        self.lbl_race_status.configure(text="🟢  Safe Increments (With Lock)", text_color=THEMES[self.current_theme]["good"])
        threading.Thread(target=self._run_race_experiment_visual, args=(True,), daemon=True).start()

    def _stop_race(self):
        self._race_running = False
        self.lbl_race_status.configure(text="⬜  Idle", text_color=THEMES[self.current_theme]["warn"])
        self.txt_race_logs.delete("1.0", "end")
        self._init_race_visual()

    def _run_race_experiment_visual(self, use_lock):
        self.txt_race_logs.delete("1.0", "end")
        self._init_race_visual()
        self.race_visual_val = 0
        lock = threading.Lock()

        def worker(w_id, start_x, start_y, color):
            for _ in range(2): # 2 رحلات لكل خيط
                if not self._race_running: return
                if use_lock: lock.acquire()
                
                self.race_visual_cars[w_id] = {'start_x': start_x, 'start_y': start_y, 'x': start_x, 'y': start_y, 'color': color, 'drawn': False, 'state': 'goto_db', 'carrying_val': ''}
                
                # رحلة للوصول لقاعدة البيانات
                time.sleep(0.5 / SimSpeed.factor)
                if not self._race_running: return
                
                # قراءة المتغير
                local_val = self.race_visual_val
                self.txt_race_logs.insert("end", f"T{w_id} read {local_val}\n")
                self.race_visual_cars[w_id]['carrying_val'] = f"+{local_val+1}"
                
                time.sleep(0.5 / SimSpeed.factor) # تأخير اصطناعي لإظهار التداخل
                
                # الكتابة
                self.race_visual_val = local_val + 1
                self.txt_race_logs.insert("end", f"T{w_id} wrote {self.race_visual_val}\n")
                
                self.race_visual_cars[w_id]['state'] = 'return'
                time.sleep(0.5 / SimSpeed.factor)
                
                self.race_visual_cars[w_id]['carrying_val'] = ''
                if use_lock: lock.release()

        t1 = threading.Thread(target=worker, args=(1, 30, 20, "#ff1744"))
        t2 = threading.Thread(target=worker, args=(2, 30, 80, "#2196f3"))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        
        if self._race_running:
            self._race_running = False
            expected = 4
            pct = (self.race_visual_val / expected) * 100
            if self.race_visual_val == expected:
                self.lbl_race_status.configure(text=f"✅ Perfect ({self.race_visual_val}/{expected})", text_color=THEMES[self.current_theme]["good"])
            else:
                self.lbl_race_status.configure(text=f"⚠️ Race Condition! ({self.race_visual_val}/{expected})", text_color=THEMES[self.current_theme]["bad"])

    # =========================================================================
    # 6) DEADLOCK SIMULATION
    # =========================================================================
    def _create_deadlock_tab(self):
        self.tab_dl.grid_columnconfigure(0, weight=1)
        self.tab_dl.grid_columnconfigure(1, weight=2)
        self.tab_dl.grid_rowconfigure(0, weight=1)
        self._dl_state = "idle" 

        ctrl = ctk.CTkFrame(self.tab_dl, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        ctrl.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")

        ctk.CTkLabel(ctrl, text="🔒  Deadlock Simulator", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=15)

        self.btn_trigger_dl = self._reg(ctk.CTkButton(ctrl, fg_color=THEMES[self.current_theme]["bad"], text_color="#fff",
                                            corner_radius=8, command=self._run_deadlock_scenario), "deadlock.btn_trigger")
        self.btn_trigger_dl.pack(pady=8, padx=20, fill="x")

        self.btn_trigger_safe_dl = self._reg(ctk.CTkButton(ctrl, fg_color=THEMES[self.current_theme]["good"], text_color="#000",
                                                 corner_radius=8, command=self._run_safe_scenario), "deadlock.btn_safe")
        self.btn_trigger_safe_dl.pack(pady=8, padx=20, fill="x")

        self.btn_reset_dl = ctk.CTkButton(ctrl, text="⏹  Reset", fg_color="#37474f", hover_color="#546e7a",
                                          text_color="#fff", corner_radius=8, command=self._reset_deadlock)
        self.btn_reset_dl.pack(pady=8, padx=20, fill="x")

        self.lbl_dl_status = self._reg(ctk.CTkLabel(ctrl, font=ctk.CTkFont(size=12, weight="bold"), text_color=THEMES[self.current_theme]["good"]), "deadlock.status_stable")
        self.lbl_dl_status.pack(pady=15)

        self.dl_disp_frame = ctk.CTkFrame(self.tab_dl, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        self.dl_disp_frame.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        ctk.CTkLabel(self.dl_disp_frame, text="4-Way Intersection (Circular Wait)", font=ctk.CTkFont(size=12, weight="bold")).pack(pady=(10, 0))

        self.dl_canvas = tk.Canvas(self.dl_disp_frame, bg=THEMES[self.current_theme]["bg"], highlightthickness=0)
        self.dl_canvas.pack(fill="both", expand=True, padx=10, pady=10)
        self._init_dl_visual()

    def _init_dl_visual(self):
        c = self.dl_canvas
        c.delete("all")
        cx, cy = 250, 180 
        w = 60 
        
        c.create_rectangle(cx-w, 0, cx+w, cy*2, fill="#1e293b", outline="")
        c.create_rectangle(0, cy-w, cx*2, cy+w, fill="#1e293b", outline="")
        c.create_rectangle(cx-w, cy-w, cx+w, cy+w, fill="#334155", outline="") # المركز الموارد

        self.dl_visual_cars = [
            {'dir': 'N', 'x': cx-20, 'y': 20, 'tx': cx-20, 'ty': 20, 'c': '#ff1744'},
            {'dir': 'S', 'x': cx+20, 'y': cy*2-20, 'tx': cx+20, 'ty': cy*2-20, 'c': '#2196f3'},
            {'dir': 'E', 'x': cx*2-20, 'y': cy-20, 'tx': cx*2-20, 'ty': cy-20, 'c': '#00e676'},
            {'dir': 'W', 'x': 20, 'y': cy+20, 'tx': 20, 'ty': cy+20, 'c': '#ff9100'}
        ]
        
        for idx, car in enumerate(self.dl_visual_cars):
            car['rect'] = c.create_rectangle(car['x']-15, car['y']-15, car['x']+15, car['y']+15, fill=car['c'])

    def _dl_animation_tick(self):
        if not hasattr(self, 'dl_visual_cars'): return
        c = self.dl_canvas
        cx, cy = 250, 180 

        for car in self.dl_visual_cars:
            if self._dl_state == "deadlock":
                if car['dir'] == 'N': car['ty'] = cy - 30
                if car['dir'] == 'S': car['ty'] = cy + 30
                if car['dir'] == 'E': car['tx'] = cx + 30
                if car['dir'] == 'W': car['tx'] = cx - 30
            elif self._dl_state == "safe":
                if car['dir'] == 'N': car['ty'] = cy * 2 + 50
                if car['dir'] == 'S': car['ty'] = -50
                if car['dir'] == 'E': car['tx'] = -50
                if car['dir'] == 'W': car['tx'] = cx * 2 + 50
            elif self._dl_state == "idle":
                pass 

            dx, dy = car['tx'] - car['x'], car['ty'] - car['y']
            if abs(dx) > 1 or abs(dy) > 1:
                sx = 3 if dx > 0 else -3 if dx < 0 else 0
                sy = 3 if dy > 0 else -3 if dy < 0 else 0
                if abs(dx) < 3: sx = dx
                if abs(dy) < 3: sy = dy
                car['x'] += sx
                car['y'] += sy
                c.move(car['rect'], sx, sy)

    def _run_deadlock_scenario(self):
        self._init_dl_visual()
        self._dl_state = "deadlock"
        self.lbl_dl_status.configure(text="⚠  DEADLOCK DETECTED", text_color=THEMES[self.current_theme]["bad"])

    def _run_safe_scenario(self):
        self._init_dl_visual()
        self._dl_state = "safe"
        self.lbl_dl_status.configure(text="✅  SAFE – Cars take turns", text_color=THEMES[self.current_theme]["good"])

    def _reset_deadlock(self):
        self._dl_state = "idle"
        self.lbl_dl_status.configure(text=t("deadlock.status_stable"), text_color=THEMES[self.current_theme]["good"])
        self._init_dl_visual()

    # =========================================================================
    # 7) SCHEDULING ALGORITHMS
    # =========================================================================
    def _create_scheduling_tab(self):
        self.tab_sched.grid_columnconfigure(0, weight=1, minsize=300)
        self.tab_sched.grid_columnconfigure(1, weight=2)
        self.tab_sched.grid_rowconfigure(0, weight=1)
        
        sidebar = ctk.CTkFrame(self.tab_sched, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        sidebar.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        
        self.combo_policy = ctk.CTkComboBox(sidebar, values=["FCFS", "SJF", "Round Robin", "Priority"], command=self._on_policy_changed)
        self.combo_policy.set(self.scheduler.policy.value if isinstance(self.scheduler.policy, SchedulingPolicy) else "FCFS")
        self.combo_policy.pack(pady=15, padx=20, fill="x")
        
        self.metrics_panel = ctk.CTkFrame(sidebar, fg_color=THEMES[self.current_theme]["bg"], corner_radius=8)
        self.metrics_panel.pack(pady=20, padx=20, fill="both", expand=True)
        
        self.lbl_avg_wait = ctk.CTkLabel(self.metrics_panel, text=t("scheduling.avg_wait", value="0.0"))
        self.lbl_avg_wait.pack(anchor="w", padx=15, pady=5)
        self.lbl_avg_turn = ctk.CTkLabel(self.metrics_panel, text=t("scheduling.avg_turn", value="0.0"))
        self.lbl_avg_turn.pack(anchor="w", padx=15, pady=5)
        
        gantt_pane = ctk.CTkFrame(self.tab_sched, fg_color=THEMES[self.current_theme]["panel"], corner_radius=12)
        gantt_pane.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")
        
        self.fig_gantt = Figure(figsize=(5, 4), dpi=100, facecolor=THEMES[self.current_theme]["panel"])
        self.ax_gantt = self.fig_gantt.add_subplot(111)
        self.canvas_gantt = FigureCanvasTkAgg(self.fig_gantt, master=gantt_pane)
        self.canvas_gantt.get_tk_widget().pack(fill="both", expand=True, padx=15, pady=15)

    def _on_policy_changed(self, val):
        try: policy_enum = SchedulingPolicy(val)
        except ValueError: policy_enum = SchedulingPolicy.FCFS
        self.scheduler.set_policy(policy_enum)

    def _create_history_tab(self):
        self.history_view = HistoryReportsTab(self.tab_hist, db_path="station.db", num_ports=4)
        self.history_view.pack(fill="both", expand=True)

    # =========================================================================
    # AUTOMATIC LOOPS
    # =========================================================================
    def _update_ui_loop(self):
        total_served = 0
        try:
            conn = sqlite3.connect("station.db")
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM charging_log")
            total_served = cursor.fetchone()[0]
            conn.close()
        except Exception: pass
            
        self.val_served.configure(text=str(total_served))
        self.val_energy.configure(text=f"{self.station.total_energy_counter:.1f} kWh")
        
        current_waiting_count = 0
        try: current_waiting_count = len(self.scheduler.queue)
        except Exception: pass
        self.val_queue.configure(text=str(current_waiting_count))

        waiting_count_visual = sum(1 for d in self.canvas_cars.values() if d["status"] == "waiting")
        self.lbl_queue_visual.configure(text=t("station.queue_count", count=waiting_count_visual))

        current_charging_count = 0
        try:
            for p_id, job in self.station.ports.items():
                if job is not None: current_charging_count += 1
        except Exception: pass
        self.val_charging.configure(text=str(current_charging_count))

        for p_id in range(1, self.station.num_ports + 1):
            if p_id in self.station.ports and self.station.ports[p_id] is None:
                active_charging_in_port = any(d["assigned_port"] == p_id and d["status"] == "charging" for d in self.canvas_cars.values())
                if not active_charging_in_port:
                    self.canvas.itemconfig(f"port_txt_{p_id}", text=t("station.port_free"), fill=THEMES[self.current_theme]["good"])
                    self.canvas.itemconfig(f"port_box_{p_id}", outline=THEMES[self.current_theme]["grid"])
                
        try:
            policy_str = self.scheduler.policy.value if isinstance(self.scheduler.policy, SchedulingPolicy) else "FCFS"
            avg_w, avg_t = self.station_db.get_avg_performance_metrics(policy_str)
            self.lbl_avg_wait.configure(text=t("scheduling.avg_wait", value=f"{avg_w:.2f}"))
            self.lbl_avg_turn.configure(text=t("scheduling.avg_turn", value=f"{avg_t:.2f}"))
        except Exception: pass
        
        self.after(200, self._update_ui_loop)

    def _update_metrics_charts(self):
        cpu_pts, ram_pts = [], []
        while not self.monitor_queue.empty():
            try:
                item = self.monitor_queue.get_nowait()
                if isinstance(item, (tuple, list)):
                    cpu_pts.append(item[0])
                    ram_pts.append(item[1])
                elif isinstance(item, dict):
                    cpu_pts.append(item.get("cpu", 0))
                    ram_pts.append(item.get("ram", 0))
            except queue.Empty: break
                
        if cpu_pts:
            self.ax_cpu.clear()
            self.ax_cpu.plot(cpu_pts, color=THEMES[self.current_theme]["accent"], lw=2)
            self.ax_cpu.set_title(t("charts.cpu"), color=THEMES[self.current_theme]["fg"], fontsize=10)
            self.ax_cpu.set_facecolor(THEMES[self.current_theme]["panel"])
            self.ax_cpu.grid(True, color=THEMES[self.current_theme]["grid"])
            
            self.ax_ram.clear()
            self.ax_ram.plot(ram_pts, color=THEMES[self.current_theme]["good"], lw=2)
            self.ax_ram.set_title(t("charts.ram"), color=THEMES[self.current_theme]["fg"], fontsize=10)
            self.ax_ram.set_facecolor(THEMES[self.current_theme]["panel"])
            self.ax_ram.grid(True, color=THEMES[self.current_theme]["grid"])
            self.canvas_sys.draw()

        self.ax_energy.clear()
        self.ax_energy.set_facecolor(THEMES[self.current_theme]["panel"])
        self.ax_energy.set_title(t("charts.energy"), color=THEMES[self.current_theme]["fg"], fontsize=11)
        self.ax_energy.bar(["Total Energy"], [self.station.total_energy_counter], color=THEMES[self.current_theme]["accent"], width=0.4)
        self.ax_energy.grid(True, color=THEMES[self.current_theme]["grid"], axis='y')
        self.canvas_stat.draw()

        self.ax_gantt.clear()
        self.ax_gantt.set_facecolor(THEMES[self.current_theme]["panel"])
        try:
            logs = self.station_db.get_recent_logs(limit=6)
            if logs:
                for idx, row in enumerate(logs):
                    start = row[3] if row[3] else time.time()
                    end = row[4] if row[4] else time.time() + 2
                    self.ax_gantt.broken_barh([(start, max(0.5, end - start))], (idx*10 + 5, 8), facecolors=THEMES[self.current_theme]["good"])
            else:
                self.ax_gantt.text(0.5, 0.5, t("charts.gantt_waiting"), color=THEMES[self.current_theme]["warn"], ha="center", va="center")
        except Exception: pass
        self.canvas_gantt.draw()

        self.after(1000, self._update_metrics_charts)

    def destroy(self):
        self.scheduler.stop()
        self.monitor_stop_event.set()
        self.monitor_process.join(timeout=1.5)
        if self.monitor_process.is_alive():
            self.monitor_process.terminate()
        super().destroy()

if __name__ == "__main__":
    app = MainApplication()
    app.mainloop()