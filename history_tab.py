"""
history_tab.py
================
تبويب "📜 السجل والتقارير" - نسخة مصلحة وآمنة 100%.
تم إصلاح خطأ الـ TclError (bad anchor "right") بتحويله إلى الاتجاه الجغرافي "e" المتوافق تماماً.
"""

import os
import csv
import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import customtkinter as ctk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from history_logic import (
    fetch_filtered_records,
    compute_port_utilization,
    compute_hourly_heatmap,
    compute_invoices,
    generate_sample_data,
    DEFAULT_PRICE_PER_KWH
)
from i18n import t, LANG

class HistoryReportsTab(ctk.CTkFrame):
    def __init__(self, parent, db_path="station.db", num_ports=4, **kwargs):
        super().__init__(parent, **kwargs)
        self.db_path = db_path
        self.num_ports = num_ports

        self._last_invoices = []

        # ===== نظام تعدد اللغات (i18n) =====
        self._i18n_widgets = []          # [(widget, key, fmt), ...]
        self._tab_keys = []              # [[key, current_display_name], ...]

        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(fill="both", expand=True, padx=10, pady=10)

        def _add_tab(key):
            name = t(key)
            tab = self.tabview.add(name)
            self._tab_keys.append([key, name])
            return tab

        self.tab_log  = _add_tab("history.tab_log")
        self.tab_util = _add_tab("history.tab_util")
        self.tab_heat = _add_tab("history.tab_heat")
        self.tab_inv  = _add_tab("history.tab_inv")

        self._build_log_tab()
        self._build_utilization_tab()
        self._build_heatmap_tab()
        self._build_invoices_tab()

        self.refresh_all()

        # الاشتراك في تغييرات اللغة
        LANG.subscribe(self._refresh_language)

    def _reg(self, widget, key, **fmt):
        """يسجّل ودجت قابلاً للترجمة، يضبط نصّه الابتدائي، ويُعيده (قابل للتسلسل)."""
        self._i18n_widgets.append((widget, key, fmt))
        widget.configure(text=t(key, **fmt))
        return widget

    def _refresh_language(self):
        """يعيد ترجمة كل عناصر تبويب السجل عند تبديل اللغة."""
        # 1) الودجتس الثابتة المسجّلة
        for widget, key, fmt in self._i18n_widgets:
            try:
                widget.configure(text=t(key, **fmt))
            except Exception:
                pass

        # 2) إعادة تسمية تبويبات السجل الفرعية
        for entry in self._tab_keys:
            key, old_name = entry
            new_name = t(key)
            if new_name != old_name:
                try:
                    self.tabview.rename(old_name, new_name)
                    entry[1] = new_name
                except Exception:
                    pass

        # 3) رؤوس جدول الـ Treeview
        self._apply_tree_headings()

        # 4) قائمة فلتر المنافذ (قيمة "الكل" تتغيّر مع اللغة)
        try:
            current = self.cmb_port_filter.get()
            was_all = current in (t("history.all"), "الكل", "All")
            options = [t("history.all")] + [str(i) for i in range(1, self.num_ports + 1)]
            self.cmb_port_filter.configure(values=options)
            self.cmb_port_filter.set(t("history.all") if was_all else current)
        except Exception:
            pass

        # 5) إعادة بناء كل المخططات والتقارير بعناوينها الجديدة
        self.refresh_all()

    def refresh_all(self):
        self.filter_records()
        self.update_utilization_chart()
        self.update_heatmap_chart()
        self.update_invoices_report()

    def _build_log_tab(self):
        filter_frame = ctk.CTkFrame(self.tab_log)
        filter_frame.pack(fill="x", padx=10, pady=10)

        # زر Refresh على أقصى اليسار
        btn_refresh = ctk.CTkButton(
            filter_frame, text="🔄  Refresh", width=110,
            fg_color="#1565c0", hover_color="#1976d2", text_color="#fff",
            corner_radius=8, font=ctk.CTkFont(size=12, weight="bold"),
            command=self.refresh_all
        )
        btn_refresh.pack(side="left", padx=15, pady=5)

        self._reg(ctk.CTkLabel(filter_frame), "history.car_name_label").pack(side="right", padx=5, pady=5)
        self.ent_car_filter = ctk.CTkEntry(filter_frame, width=140, placeholder_text=t("history.car_name_placeholder"))
        self.ent_car_filter.pack(side="right", padx=10, pady=5)

        self._reg(ctk.CTkLabel(filter_frame), "history.port_label").pack(side="right", padx=5, pady=5)
        ports_options = [t("history.all")] + [str(i) for i in range(1, self.num_ports + 1)]
        self.cmb_port_filter = ctk.CTkComboBox(filter_frame, values=ports_options, width=90)
        self.cmb_port_filter.set(t("history.all"))
        self.cmb_port_filter.pack(side="right", padx=10, pady=5)

        btn_filter = self._reg(ctk.CTkButton(filter_frame, width=100, command=self.filter_records), "history.btn_filter")
        btn_filter.pack(side="right", padx=20, pady=5)

        grid_frame = ctk.CTkFrame(self.tab_log)
        grid_frame.pack(fill="both", expand=True, padx=10, pady=5)

        columns = ("id", "car", "port", "energy", "start", "end", "policy")
        self.tree = ttk.Treeview(grid_frame, columns=columns, show="headings")

        self._apply_tree_headings()

        # تم تبديل "right" الخاطئة بـ "e" المتوافقة مع تيكنتر
        self.tree.column("#0", width=0, stretch=tk.NO)
        self.tree.column("id", width=80, anchor="center")
        self.tree.column("car", width=180, anchor="e")       
        self.tree.column("port", width=100, anchor="center")
        self.tree.column("energy", width=140, anchor="center")
        self.tree.column("start", width=160, anchor="center")
        self.tree.column("end", width=160, anchor="center")
        self.tree.column("policy", width=120, anchor="center")
        
        scrollbar = ttk.Scrollbar(grid_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        
        scrollbar.pack(side="left", fill="y")
        self.tree.pack(fill="both", expand=True, side="right")

    def _apply_tree_headings(self):
        """يضبط (أو يعيد ضبط) عناوين أعمدة الجدول باللغة الحالية."""
        self.tree.heading("id", text=t("history.col_id"))
        self.tree.heading("car", text=t("history.col_car"))
        self.tree.heading("port", text=t("history.col_port"))
        self.tree.heading("energy", text=t("history.col_energy"))
        self.tree.heading("start", text=t("history.col_start"))
        self.tree.heading("end", text=t("history.col_end"))
        self.tree.heading("policy", text=t("history.col_policy"))

    def filter_records(self):
        car_q = self.ent_car_filter.get().strip()
        port_q = self.cmb_port_filter.get()
        p_idx = None if port_q in (t("history.all"), "الكل", "All") else int(port_q)
        
        records = fetch_filtered_records(self.db_path, car_name=car_q, port_id=p_idx)
        
        for row in self.tree.get_children():
            self.tree.delete(row)
            
        for r in records:
            row = list(r)
            if row[3] is not None:
                row[3] = round(row[3], 2)
            if row[4]:  # start_time
                row[4] = datetime.datetime.fromtimestamp(row[4]).strftime("%Y-%m-%d %H:%M:%S")
            if row[5]:  # end_time
                row[5] = datetime.datetime.fromtimestamp(row[5]).strftime("%Y-%m-%d %H:%M:%S")
            self.tree.insert("", "end", values=row)

    def _build_utilization_tab(self):
        util_top = ctk.CTkFrame(self.tab_util, fg_color="transparent")
        util_top.pack(fill="x", padx=15, pady=(10, 0))

        ctk.CTkButton(util_top, text="🔄  Refresh Chart", width=140,
                      fg_color="#1565c0", hover_color="#1976d2", text_color="#fff",
                      corner_radius=8, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self.update_utilization_chart).pack(side="left")

        self.util_panel = ctk.CTkFrame(self.tab_util)
        self.util_panel.pack(fill="both", expand=True, padx=15, pady=10)
        
        self.util_fig = Figure(figsize=(5, 4), dpi=100)
        self.util_canvas = FigureCanvasTkAgg(self.util_fig, master=self.util_panel)
        self.util_canvas.get_tk_widget().pack(fill="both", expand=True)

    def update_utilization_chart(self):
        self.util_fig.clear()
        utils = compute_port_utilization(self.db_path, self.num_ports)
        
        ax = self.util_fig.add_subplot(111)
        ports = [f"Port #{i}" for i in range(1, self.num_ports + 1)]
        rates = [utils.get(i, 0.0) for i in range(1, self.num_ports + 1)]
        
        ax.set_facecolor("#1e2235")
        self.util_fig.patch.set_facecolor("#0f111a")
        
        bars = ax.bar(ports, rates, color="#00f2fe", width=0.5, edgecolor="#2d324f")
        ax.set_ylim(0, max(rates + [10, 100]))
        ax.set_title(t("history.util_title"), color="#e6eaf8", fontname="Segoe UI", fontsize=12, fontweight="bold")
        ax.tick_params(colors="#e6eaf8")
        
        for bar in bars:
            yval = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2.0, yval + 1, f"{yval:.1f}%", ha='center', va='bottom', color='#00e676', fontweight='bold')
            
        for spine in ax.spines.values():
            spine.set_color("#2d324f")
            
        ax.grid(True, axis='y', linestyle='--', alpha=0.3, color="#2d324f")
        self.util_canvas.draw_idle()

    def _build_heatmap_tab(self):
        heat_top = ctk.CTkFrame(self.tab_heat, fg_color="transparent")
        heat_top.pack(fill="x", padx=15, pady=(10, 0))

        ctk.CTkButton(heat_top, text="🔄  Refresh Heatmap", width=150,
                      fg_color="#1565c0", hover_color="#1976d2", text_color="#fff",
                      corner_radius=8, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self.update_heatmap_chart).pack(side="left")

        self.heat_panel = ctk.CTkFrame(self.tab_heat)
        self.heat_panel.pack(fill="both", expand=True, padx=15, pady=10)
        
        self.heat_fig = Figure(figsize=(6, 4), dpi=100)
        self.heat_canvas = FigureCanvasTkAgg(self.heat_fig, master=self.heat_panel)
        self.heat_canvas.get_tk_widget().pack(fill="both", expand=True)

    def update_heatmap_chart(self):
        self.heat_fig.clear()
        matrix = compute_hourly_heatmap(self.db_path, self.num_ports)
        
        ax = self.heat_fig.add_subplot(111)
        ax.set_facecolor("#1e2235")
        self.heat_fig.patch.set_facecolor("#0f111a")
        
        im = ax.imshow(matrix, cmap="YlOrRd", aspect="auto")
        
        ax.set_yticks(range(self.num_ports))
        ax.set_yticklabels([f"Port {i+1}" for i in range(self.num_ports)], color="#e6eaf8")
        
        hours_labels = [f"{i}:00" for i in range(24)]
        ax.set_xticks(range(24))
        ax.set_xticklabels(hours_labels, rotation=45, color="#e6eaf8", fontsize=8)
        
        ax.set_title(t("history.heat_title"), color="#e6eaf8", fontname="Segoe UI", fontsize=12, fontweight="bold")
        
        for spine in ax.spines.values():
            spine.set_color("#2d324f")
            
        self.heat_canvas.draw_idle()

    def _build_invoices_tab(self):
        top_bar = ctk.CTkFrame(self.tab_inv)
        top_bar.pack(fill="x", padx=10, pady=10)
        
        self._reg(ctk.CTkLabel(top_bar), "history.price_label").pack(side="right", padx=5)
        self.ent_price = ctk.CTkEntry(top_bar, width=80)
        self.ent_price.insert(0, str(DEFAULT_PRICE_PER_KWH))
        self.ent_price.pack(side="right", padx=10)

        btn_calc = self._reg(ctk.CTkButton(top_bar, command=self.update_invoices_report, width=120), "history.btn_recalc")
        btn_calc.pack(side="right", padx=10)

        btn_export = self._reg(ctk.CTkButton(top_bar, fg_color="#00e676", hover_color="#00c853", text_color="#0f111a", command=self.export_invoices_csv, width=160), "history.btn_export")
        btn_export.pack(side="left", padx=15)
        
        self.txt_inv_report = tk.Text(self.tab_inv, font=("Consolas", 11), bg="#1e2235", fg="#e6eaf8", bd=0, padx=15, pady=15)
        self.txt_inv_report.pack(fill="both", expand=True, padx=10, pady=5)

    def update_invoices_report(self):
        try:
            price = float(self.ent_price.get().strip())
        except ValueError:
            price = DEFAULT_PRICE_PER_KWH
            self.ent_price.delete(0, tk.END)
            self.ent_price.insert(0, str(price))
            
        invoices = compute_invoices(self.db_path, price_per_kwh=price)
        self._last_invoices = invoices
        
        self.txt_inv_report.delete("1.0", tk.END)
        
        header = f"{t('history.inv_col_car_id'):<12}{t('history.inv_col_car_name'):<25}{t('history.inv_col_sessions'):<12}{t('history.inv_col_total_kwh'):<25}{t('history.inv_col_cost'):<15}\n"
        separator = "="*85 + "\n"

        self.txt_inv_report.insert(tk.END, t("history.inv_header_title") + "\n")
        self.txt_inv_report.insert(tk.END, separator)
        self.txt_inv_report.insert(tk.END, header)
        self.txt_inv_report.insert(tk.END, separator)

        total_revenue = 0.0
        for inv in invoices:
            row_str = f"{inv['car_id']:<14}{inv['car_name']:<25}{inv['sessions']:<14}{inv['total_kwh']:<28.1f}${inv['cost']:<15.2f}\n"
            self.txt_inv_report.insert(tk.END, row_str)
            total_revenue += inv['cost']

        self.txt_inv_report.insert(tk.END, separator)
        self.txt_inv_report.insert(tk.END, t("history.inv_total", total=f"{total_revenue:.2f}") + "\n")

    def export_invoices_csv(self):
        if not self._last_invoices:
            messagebox.showwarning(t("history.export_warn_title"), t("history.export_warn_msg"))
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                             filetypes=[("CSV Files", "*.csv")],
                                             initialfile="EV_Station_Invoices.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([t("history.csv_car_id"), t("history.csv_car_name"), t("history.csv_sessions"), t("history.csv_total_kwh"), t("history.csv_cost")])
                for inv in self._last_invoices:
                    writer.writerow([inv["car_id"], inv["car_name"], inv["sessions"],
                                      inv["total_kwh"], inv["cost"]])
            messagebox.showinfo(t("history.export_success_title"), t("history.export_success_msg", path=path))
        except Exception as e:
            messagebox.showerror(t("history.export_error_title"), t("history.export_error_msg", error=str(e)))

if __name__ == "__main__":
    demo_db = "station_demo.db"
    if not os.path.exists(demo_db):
        generate_sample_data(demo_db, num_ports=4, num_sessions=150, days_back=7)

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    root = ctk.CTk()
    root.title(t("history.standalone_title"))
    root.geometry("1000x650")
    
    widget = HistoryReportsTab(root, db_path=demo_db, num_ports=4)
    widget.pack(fill="both", expand=True)
    
    root.mainloop()