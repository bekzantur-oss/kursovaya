"""Графический интерфейс приложения (Tkinter)."""
import calendar
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from planner.models import PRIORITIES, StudyTask
from planner.service import (
    MAX_DAILY_LIMIT,
    MIN_DAILY_LIMIT,
    PRIORITY_FILTERS,
    REMINDER_DAYS,
    STATUS_FILTERS,
    StudyPlanner,
)
from planner.storage import JsonStorage, StorageError

MONTH_NAMES = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
WEEKDAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

COLOR_NORMAL = "#ffffff"
COLOR_HAS_TASKS = "#fff3c4"
COLOR_OVERDUE = "#f8d0d0"
COLOR_SELECTED = "#cfe3ff"
COLOR_TODAY_BORDER = "#2f6fdb"
COLOR_FRAME = "#f0f0f0"
COLOR_RED = "#c00000"
UPDATE_INTERVAL_MS = 30000  # автообновление каждые 30 секунд


class TaskDialog(tk.Toplevel):
    """Окно создания и редактирования задания."""

    def __init__(self, parent, subjects, default_date, task=None):
        super().__init__(parent)
        self.result = None
        self.task = task
        self.title("Редактирование задания" if task else "Новое задание")
        self.resizable(False, False)
        self.transient(parent)

        self.title_var = tk.StringVar(value=task.title if task else "")
        self.subject_var = tk.StringVar(
            value=task.subject if task else (subjects[0] if subjects else "")
        )
        self.date_var = tk.StringVar(
            value=task.due_date if task else default_date
        )
        self.priority_var = tk.StringVar(
            value=task.priority if task else "Средний"
        )
        self.hours_var = tk.StringVar(
            value=f"{task.estimated_hours:g}" if task else "1"
        )
        self.completed_var = tk.BooleanVar(
            value=task.completed if task else False
        )
        self.start_var = tk.StringVar(value=task.start_date if task else "")
        self.actual_var = tk.StringVar(
            value=f"{task.actual_hours:g}" if task else "0"
        )

        frame = ttk.Frame(self, padding=15)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Название задания:").pack(anchor="w")
        ttk.Entry(frame, textvariable=self.title_var, width=48).pack(
            fill="x", pady=(0, 8)
        )

        ttk.Label(frame, text="Предмет:").pack(anchor="w")
        ttk.Combobox(
            frame, textvariable=self.subject_var,
            values=subjects, state="readonly",
        ).pack(fill="x", pady=(0, 8))

        ttk.Label(frame, text="Описание:").pack(anchor="w")
        self.description_text = tk.Text(frame, height=4, wrap="word")
        self.description_text.pack(fill="x", pady=(0, 8))
        if task:
            self.description_text.insert("1.0", task.description)

        ttk.Label(frame, text="Срок выполнения (ГГГГ-ММ-ДД):").pack(anchor="w")
        ttk.Entry(frame, textvariable=self.date_var).pack(fill="x", pady=(0, 8))

        ttk.Label(frame, text="Приоритет:").pack(anchor="w")
        ttk.Combobox(
            frame, textvariable=self.priority_var,
            values=list(PRIORITIES), state="readonly",
        ).pack(fill="x", pady=(0, 8))

        ttk.Label(frame, text="Предполагаемое время выполнения, ч:").pack(
            anchor="w"
        )
        ttk.Spinbox(
            frame, from_=0.5, to=24, increment=0.5,
            textvariable=self.hours_var,
        ).pack(fill="x", pady=(0, 8))

        ttk.Label(
            frame,
            text="Начать работу с (необязательно, ГГГГ-ММ-ДД):",
        ).pack(anchor="w")
        ttk.Entry(frame, textvariable=self.start_var).pack(fill="x", pady=(0, 8))

        ttk.Label(frame, text="Фактически затрачено, ч:").pack(anchor="w")
        ttk.Spinbox(
            frame, from_=0, to=1000, increment=0.5,
            textvariable=self.actual_var,
        ).pack(fill="x", pady=(0, 8))

        ttk.Checkbutton(
            frame, text="Задание выполнено", variable=self.completed_var
        ).pack(anchor="w", pady=4)

        ttk.Button(frame, text="Сохранить", command=self.save).pack(
            fill="x", pady=(10, 4)
        )
        ttk.Button(frame, text="Отмена", command=self.destroy).pack(fill="x")

        self.wait_visibility()
        self.grab_set()

    def save(self):
        try:
            hours = float(self.hours_var.get().replace(",", "."))
            spent = float(self.actual_var.get().replace(",", ".") or 0)
        except ValueError:
            messagebox.showerror(
                "Ошибка ввода",
                "Время выполнения и затраченное время должны быть числами "
                "(например, 1.5).",
                parent=self,
            )
            return
        task = StudyTask(
            task_id=self.task.task_id if self.task else 0,
            title=self.title_var.get().strip(),
            subject=self.subject_var.get().strip(),
            description=self.description_text.get("1.0", "end").strip(),
            due_date=self.date_var.get().strip(),
            priority=self.priority_var.get(),
            estimated_hours=hours,
            completed=self.completed_var.get(),
            start_date=self.start_var.get().strip(),
            actual_hours=spent,
        )
        try:
            task.validate()
        except ValueError as error:
            messagebox.showerror("Ошибка ввода", str(error), parent=self)
            return
        self.result = task
        self.destroy()


class SubjectsDialog(tk.Toplevel):
    """Окно управления учебными предметами."""

    def __init__(self, parent, planner):
        super().__init__(parent)
        self.planner = planner
        self.title("Учебные предметы")
        self.geometry("360x430")
        self.resizable(False, False)
        self.transient(parent)
        self.name_var = tk.StringVar()

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Список предметов:").pack(anchor="w")
        self.listbox = tk.Listbox(frame, height=9, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=(0, 8))

        ttk.Label(frame, text="Название нового предмета:").pack(anchor="w")
        entry = ttk.Entry(frame, textvariable=self.name_var)
        entry.pack(fill="x", pady=(0, 6))
        entry.bind("<Return>", lambda event: self.add_subject())

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Добавить", command=self.add_subject).pack(
            side="left", expand=True, fill="x", padx=(0, 3)
        )
        ttk.Button(
            buttons, text="Удалить выбранный", command=self.delete_subject
        ).pack(side="left", expand=True, fill="x", padx=(3, 0))
        ttk.Button(
            frame, text="Переименовать выбранный", command=self.rename_subject
        ).pack(fill="x", pady=(6, 0))
        ttk.Button(frame, text="Закрыть", command=self.destroy).pack(
            fill="x", pady=(8, 0)
        )

        self.refresh()
        entry.focus_set()
        self.wait_visibility()
        self.grab_set()

    def refresh(self):
        self.listbox.delete(0, "end")
        for name in self.planner.subject_names():
            self.listbox.insert("end", name)

    def add_subject(self):
        try:
            self.planner.add_subject(self.name_var.get())
        except (ValueError, StorageError) as error:
            messagebox.showerror("Ошибка", str(error), parent=self)
            return
        self.name_var.set("")
        self.refresh()

    def rename_subject(self):
        selection = self.listbox.curselection()
        if not selection:
            messagebox.showwarning(
                "Выбор предмета", "Сначала выберите предмет в списке.",
                parent=self,
            )
            return
        old_name = self.listbox.get(selection[0])
        new_name = simpledialog.askstring(
            "Переименование", f"Новое название предмета «{old_name}»:",
            initialvalue=old_name, parent=self,
        )
        if new_name is None:
            return
        try:
            self.planner.rename_subject(old_name, new_name)
        except (ValueError, StorageError) as error:
            messagebox.showerror("Ошибка", str(error), parent=self)
            return
        self.refresh()

    def delete_subject(self):
        selection = self.listbox.curselection()
        if not selection:
            messagebox.showwarning(
                "Выбор предмета", "Сначала выберите предмет в списке.",
                parent=self,
            )
            return
        name = self.listbox.get(selection[0])
        if not messagebox.askyesno(
            "Подтверждение", f"Удалить предмет «{name}»?", parent=self
        ):
            return
        try:
            self.planner.delete_subject(name)
        except (ValueError, StorageError) as error:
            messagebox.showerror("Ошибка", str(error), parent=self)
            return
        self.refresh()


class SettingsDialog(tk.Toplevel):
    """Окно настройки максимальной учебной нагрузки на день."""

    def __init__(self, parent, planner):
        super().__init__(parent)
        self.planner = planner
        self.title("Настройки")
        self.resizable(False, False)
        self.transient(parent)
        self.limit_var = tk.StringVar(value=f"{planner.daily_limit:g}")

        frame = ttk.Frame(self, padding=15)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text=f"Максимальная нагрузка на день, ч "
                 f"({MIN_DAILY_LIMIT:g}–{MAX_DAILY_LIMIT:g}):",
        ).pack(anchor="w")
        ttk.Spinbox(
            frame, from_=MIN_DAILY_LIMIT, to=MAX_DAILY_LIMIT, increment=0.5,
            textvariable=self.limit_var,
        ).pack(fill="x", pady=(4, 12))
        ttk.Button(frame, text="Сохранить", command=self.save).pack(fill="x")
        ttk.Button(frame, text="Отмена", command=self.destroy).pack(
            fill="x", pady=(6, 0)
        )
        self.wait_visibility()
        self.grab_set()

    def save(self):
        try:
            limit = float(self.limit_var.get().replace(",", "."))
            self.planner.set_daily_limit(limit)
        except (ValueError, StorageError) as error:
            text = str(error)
            if text.startswith("could not convert"):
                text = "Введите число, например 6 или 4,5."
            messagebox.showerror("Ошибка", text, parent=self)
            return
        self.destroy()


class StatsDialog(tk.Toplevel):
    """Статистика по предметам: таблица и диаграмма выполнения."""

    def __init__(self, parent, planner):
        super().__init__(parent)
        self.title("Статистика по предметам")
        self.geometry("720x520")
        self.transient(parent)
        rows = planner.subject_statistics()

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        columns = ("subject", "total", "done", "percent", "left", "spent", "overdue")
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=7)
        heads = {
            "subject": ("Предмет", 170), "total": ("Заданий", 70),
            "done": ("Выполнено", 85), "percent": ("%", 50),
            "left": ("Осталось, ч", 90), "spent": ("Затрачено, ч", 95),
            "overdue": ("Просрочено", 85),
        }
        for key, (text, width) in heads.items():
            tree.heading(key, text=text)
            tree.column(key, width=width, anchor="w" if key == "subject" else "center")
        for row in rows:
            tree.insert("", "end", values=(
                row["subject"], row["total"], row["completed"],
                f"{row['percent']}%", f"{row['remaining_hours']:g}",
                f"{row['spent_hours']:g}", row["overdue"],
            ))
        tree.pack(fill="x")

        ttk.Label(
            frame, text="Диаграмма: процент выполненных заданий по предметам",
            font=("Arial", 11, "bold"),
        ).pack(anchor="w", pady=(12, 4))
        canvas = tk.Canvas(frame, height=240, bg="white", highlightthickness=1)
        canvas.pack(fill="both", expand=True)
        self.draw_chart(canvas, rows)
        ttk.Button(frame, text="Закрыть", command=self.destroy).pack(
            anchor="e", pady=(8, 0)
        )

    @staticmethod
    def draw_chart(canvas, rows):
        if not rows:
            canvas.create_text(20, 20, anchor="nw", text="Нет предметов.")
            return
        left, bottom, top, height_max = 50, 200, 20, 180
        canvas.create_line(left, top, left, bottom, fill="#555555")
        canvas.create_line(left, bottom, 690, bottom, fill="#555555")
        for mark in (0, 50, 100):
            y = bottom - height_max * mark / 100
            canvas.create_text(left - 6, y, anchor="e", text=f"{mark}%")
            canvas.create_line(left, y, 690, y, fill="#e0e0e0")
        step = min(110, 620 // len(rows))
        for index, row in enumerate(rows):
            x = left + 20 + index * step
            bar_top = bottom - height_max * row["percent"] / 100
            canvas.create_rectangle(x, bar_top, x + step - 30, bottom,
                                    fill="#4f81bd", outline="")
            canvas.create_text(x + (step - 30) / 2, bar_top - 8,
                               text=f"{row['percent']}%")
            name = row["subject"]
            if len(name) > 12:
                name = name[:11] + "…"
            canvas.create_text(x + (step - 30) / 2, bottom + 12, text=name)


class TrashDialog(tk.Toplevel):
    """Корзина: восстановление удалённых заданий."""

    def __init__(self, parent, planner):
        super().__init__(parent)
        self.planner = planner
        self.title("Корзина")
        self.geometry("460x360")
        self.transient(parent)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Удалённые задания:").pack(anchor="w")
        self.listbox = tk.Listbox(frame, height=10, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=(0, 8))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Восстановить", command=self.restore).pack(
            side="left", expand=True, fill="x", padx=(0, 3)
        )
        ttk.Button(buttons, text="Очистить корзину", command=self.purge).pack(
            side="left", expand=True, fill="x", padx=(3, 0)
        )
        ttk.Button(frame, text="Закрыть", command=self.destroy).pack(
            fill="x", pady=(8, 0)
        )
        self.refresh()

    def refresh(self):
        self.listbox.delete(0, "end")
        for task in self.planner.trash:
            self.listbox.insert(
                "end", f"{task.title} — {task.subject}, срок {task.due_date}"
            )

    def restore(self):
        selection = self.listbox.curselection()
        if not selection:
            messagebox.showwarning(
                "Выбор задания", "Сначала выберите задание.", parent=self
            )
            return
        task = self.planner.trash[selection[0]]
        try:
            self.planner.restore_task(task.task_id)
        except (ValueError, StorageError) as error:
            messagebox.showerror("Ошибка", str(error), parent=self)
            return
        self.refresh()

    def purge(self):
        if not self.planner.trash:
            return
        if not messagebox.askyesno(
            "Подтверждение", "Удалить все задания из корзины навсегда?",
            parent=self,
        ):
            return
        try:
            self.planner.purge_trash()
        except StorageError as error:
            messagebox.showerror("Ошибка", str(error), parent=self)
            return
        self.refresh()


class CalendarView(ttk.Frame):
    """Календарь учебных заданий на месяц."""

    def __init__(self, parent, planner):
        super().__init__(parent, padding=8)
        self.planner = planner
        today = planner.today()
        self.year, self.month = today.year, today.month
        self.selected = today
        self.cells = {}
        self.day_of_cell = {}

        header = ttk.Frame(self)
        header.pack(fill="x")
        ttk.Button(header, text="<", width=3, command=self.prev_month).pack(
            side="left"
        )
        self.month_label = ttk.Label(
            header, font=("Arial", 13, "bold"), anchor="center"
        )
        self.month_label.pack(side="left", expand=True, fill="x")
        ttk.Button(header, text=">", width=3, command=self.next_month).pack(
            side="right"
        )

        grid = tk.Frame(self, bg=COLOR_FRAME)
        grid.pack(fill="x", pady=8)
        for column in range(7):
            grid.columnconfigure(column, weight=1, uniform="day")
            tk.Label(
                grid, text=WEEKDAY_NAMES[column], bg=COLOR_FRAME,
                font=("Arial", 10, "bold"),
            ).grid(row=0, column=column, sticky="nsew")
        for row in range(1, 7):
            for column in range(7):
                cell = tk.Label(
                    grid, text="", relief="groove", bd=1, height=3,
                    justify="center", cursor="hand2",
                    highlightthickness=2, highlightbackground=COLOR_FRAME,
                )
                cell.grid(row=row, column=column, sticky="nsew", padx=1, pady=1)
                cell.bind(
                    "<Button-1>",
                    lambda event, r=row, c=column: self.select_cell(r, c),
                )
                self.cells[(row, column)] = cell

        self.details_label = ttk.Label(self, text="", justify="left")
        self.details_label.pack(anchor="w", pady=(0, 4))
        self.day_list = tk.Listbox(self, height=6)
        self.day_list.pack(fill="both", expand=True)
        self.refresh()

    def go_to_today(self):
        today = self.planner.today()
        self.year, self.month, self.selected = today.year, today.month, today
        self.refresh()

    def prev_month(self):
        self._shift_month(-1)

    def next_month(self):
        self._shift_month(1)

    def _shift_month(self, delta):
        index = self.year * 12 + (self.month - 1) + delta
        self.year, self.month = index // 12, index % 12 + 1
        today = self.planner.today()
        if (self.year, self.month) == (today.year, today.month):
            self.selected = today
        else:
            self.selected = date(self.year, self.month, 1)
        self.refresh()

    def select_cell(self, row, column):
        day = self.day_of_cell.get((row, column), 0)
        if day:
            self.selected = date(self.year, self.month, day)
            self.refresh()

    def refresh(self):
        self.month_label.config(
            text=f"{MONTH_NAMES[self.month - 1]} {self.year}"
        )
        summary = self.planner.month_summary(self.year, self.month)
        weeks = calendar.monthcalendar(self.year, self.month)
        today = self.planner.today()
        for row in range(1, 7):
            week = weeks[row - 1] if row - 1 < len(weeks) else [0] * 7
            for column in range(7):
                day = week[column]
                cell = self.cells[(row, column)]
                self.day_of_cell[(row, column)] = day
                if not day:
                    cell.config(
                        text="", bg=COLOR_FRAME,
                        highlightbackground=COLOR_FRAME,
                    )
                    continue
                info = summary.get(day)
                current = date(self.year, self.month, day)
                text = str(day)
                background = COLOR_NORMAL
                if info:
                    text += f"\n{info['count']} зад. · {info['hours']:g} ч"
                    background = (
                        COLOR_OVERDUE if info["overdue"] else COLOR_HAS_TASKS
                    )
                if current == self.selected:
                    background = COLOR_SELECTED
                border = COLOR_TODAY_BORDER if current == today else COLOR_FRAME
                cell.config(text=text, bg=background, highlightbackground=border)
        self.show_day_details()

    def show_day_details(self):
        day = self.selected
        day_hours = self.planner.day_workload(day)
        week_hours = self.planner.week_workload(day)
        text = (
            f"{day.strftime('%d.%m.%Y')}: нагрузка на день — {day_hours:g} ч, "
            f"на неделю — {week_hours:g} ч"
        )
        limit = self.planner.daily_limit
        if day_hours > limit:
            text += f" (больше заданного предела {limit:g} ч в день)"
        self.details_label.config(text=text)
        self.day_list.delete(0, "end")
        for index, task in enumerate(self.planner.active_tasks_on(day)):
            if task.completed:
                mark = " [выполнено]"
            elif task.due_day() == day:
                mark = " [срок сегодня]" if day == self.planner.today() else " [срок]"
            else:
                mark = ""
            self.day_list.insert(
                "end",
                f"{task.title} — {task.subject}, {task.priority}, "
                f"{task.share_per_day():g} ч/день из {task.estimated_hours:g} ч{mark}",
            )
            if self.planner.is_overdue(task):
                self.day_list.itemconfig(index, foreground=COLOR_RED)


class StudyPlannerApp:
    """Главное окно приложения."""

    def __init__(self, data_file=None):
        if data_file is None:
            base_dir = Path(__file__).resolve().parent.parent
            data_file = base_dir / "data" / "planner_data.json"
        self.planner = StudyPlanner(JsonStorage(data_file))

        self.root = tk.Tk()
        self.root.title("Планировщик учебного времени")
        self.root.geometry("1100x700")
        self.root.minsize(900, 600)

        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Все")
        self.priority_var = tk.StringVar(value="Все")
        self.last_day = self.planner.today()
        self.build_interface()
        self.refresh_all()
        self.root.bind("<FocusIn>", self.on_focus)
        self.root.after(300, self.show_startup_messages)
        self.root.after(UPDATE_INTERVAL_MS, self.periodic_update)

    # ---------- построение интерфейса ----------
    def build_interface(self):
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)
        tasks_tab = ttk.Frame(notebook, padding=10)
        notebook.add(tasks_tab, text="Задания")
        self.calendar_view = CalendarView(notebook, self.planner)
        notebook.add(self.calendar_view, text="Календарь")

        ttk.Label(
            tasks_tab, text="Планировщик учебного времени",
            font=("Arial", 18, "bold"),
        ).pack(pady=(0, 8))

        controls = ttk.Frame(tasks_tab)
        controls.pack(fill="x", pady=(4, 0))
        for text, command in (
            ("Добавить задание", self.add_task),
            ("Изменить", self.edit_task),
            ("Удалить", self.delete_task),
            ("Выполнено / отменить", self.toggle_task),
        ):
            ttk.Button(controls, text=text, command=command).pack(
                side="left", padx=3
            )
        extra = ttk.Frame(tasks_tab)
        extra.pack(fill="x", pady=(4, 0))
        for text, command in (
            ("Предметы", self.manage_subjects),
            ("Статистика", self.show_statistics),
            ("Корзина", self.show_trash),
            ("Экспорт в CSV (Excel)", self.export_csv),
            ("Настройки", self.show_settings),
        ):
            ttk.Button(extra, text=text, command=command).pack(
                side="left", padx=3
            )

        filters = ttk.Frame(tasks_tab)
        filters.pack(fill="x", pady=8)
        ttk.Label(filters, text="Поиск:").pack(side="left")
        search_entry = ttk.Entry(filters, textvariable=self.search_var, width=28)
        search_entry.pack(side="left", padx=5)
        search_entry.bind("<KeyRelease>", lambda event: self.refresh_table())

        ttk.Label(filters, text="Статус:").pack(side="left", padx=(12, 4))
        status_box = ttk.Combobox(
            filters, textvariable=self.status_var,
            values=list(STATUS_FILTERS), state="readonly", width=16,
        )
        status_box.pack(side="left")
        status_box.bind("<<ComboboxSelected>>", lambda event: self.refresh_table())

        ttk.Label(filters, text="Приоритет:").pack(side="left", padx=(12, 4))
        priority_box = ttk.Combobox(
            filters, textvariable=self.priority_var,
            values=list(PRIORITY_FILTERS), state="readonly", width=12,
        )
        priority_box.pack(side="left")
        priority_box.bind(
            "<<ComboboxSelected>>", lambda event: self.refresh_table()
        )
        ttk.Button(filters, text="Сбросить", command=self.reset_filters).pack(
            side="left", padx=10
        )

        self.reminder_label = tk.Label(
            tasks_tab, text="", anchor="w", justify="left",
            bg="#fff3c4", padx=8, pady=4,
        )
        self.reminder_label.pack(fill="x", pady=(0, 6))

        table_frame = ttk.Frame(tasks_tab)
        table_frame.pack(fill="both", expand=True)
        columns = ("id", "title", "subject", "date", "priority", "hours", "spent", "status")
        self.tree = ttk.Treeview(
            table_frame, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "id": ("№", 45), "title": ("Задание", 290),
            "subject": ("Предмет", 150), "date": ("Срок", 105),
            "priority": ("Приоритет", 95), "hours": ("План, ч", 70),
            "spent": ("Факт, ч", 70), "status": ("Статус", 120),
        }
        for key, (text, width) in headings.items():
            self.tree.heading(key, text=text)
            anchor = "w" if key in ("title", "subject") else "center"
            self.tree.column(key, width=width, anchor=anchor)
        scrollbar = ttk.Scrollbar(
            table_frame, orient="vertical", command=self.tree.yview
        )
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.tag_configure(
            "overdue", foreground=COLOR_RED, background="#fde8e8"
        )
        self.tree.tag_configure("done", foreground="#808080")
        self.tree.tag_configure("soon", foreground="#b36b00")
        self.tree.bind("<Double-1>", lambda event: self.edit_task())

        bottom = ttk.Frame(tasks_tab)
        bottom.pack(fill="x", pady=(8, 0))
        self.progress = ttk.Progressbar(bottom, maximum=100, length=260)
        self.progress.pack(side="left")
        self.percent_label = ttk.Label(bottom, text="", font=("Arial", 11, "bold"))
        self.percent_label.pack(side="left", padx=8)
        self.statistics_label = ttk.Label(bottom, text="", font=("Arial", 11))
        self.statistics_label.pack(side="left", padx=12)

        self.workload_label = ttk.Label(tasks_tab, text="", font=("Arial", 11))
        self.workload_label.pack(anchor="w", pady=(6, 0))
        self.debt_label = ttk.Label(tasks_tab, text="", font=("Arial", 11))
        self.debt_label.pack(anchor="w", pady=(2, 0))

    # ---------- обновление данных на экране ----------
    def refresh_all(self):
        self.refresh_table()
        self.calendar_view.refresh()

    def refresh_table(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        planner = self.planner
        tasks = planner.get_view(
            self.search_var.get(), self.status_var.get(), self.priority_var.get()
        )
        soon_ids = {task.task_id for task in planner.get_reminders()}
        for task in tasks:
            status = planner.status_of(task)
            if task.completed:
                tags = ("done",)
            elif status == "Просрочено":
                tags = ("overdue",)
            elif task.task_id in soon_ids:
                tags = ("soon",)
            else:
                tags = ()
            self.tree.insert(
                "", "end", iid=str(task.task_id), tags=tags,
                values=(
                    task.task_id, task.title, task.subject, task.due_date,
                    task.priority, f"{task.estimated_hours:g}",
                    f"{task.actual_hours:g}", status,
                ),
            )
        self.update_summary()

    def update_summary(self):
        planner = self.planner
        stats = planner.get_statistics()
        self.progress["value"] = stats["percent"]
        self.percent_label.config(text=f"Выполнено: {stats['percent']}%")
        self.statistics_label.config(
            text=(
                f"Всего: {stats['total']} | Выполнено: {stats['completed']} | "
                f"Осталось: {stats['remaining']} | Просрочено: {stats['overdue']}"
            )
        )
        today = planner.today()
        day_hours = planner.day_workload(today)
        week_hours = planner.week_workload(today)
        debt_hours = planner.overdue_hours()
        debt_count = stats["overdue"]
        self.workload_label.config(
            text=(
                f"Учебная нагрузка: сегодня — {day_hours:.1f} ч "
                f"(предел {planner.daily_limit:g} ч), "
                f"на текущую неделю — {week_hours:.1f} ч"
            ),
            foreground=COLOR_RED if day_hours > planner.daily_limit else "black",
        )
        self.debt_label.config(
            text=(
                f"Задолженность по просроченным заданиям: {debt_hours:.1f} ч "
                f"({debt_count} зад.)"
            ),
            foreground=COLOR_RED if debt_count else "black",
        )
        self.reminder_label.config(text=self.reminder_summary())

    def reminder_summary(self):
        planner = self.planner
        overdue = planner.get_statistics()["overdue"]
        soon = len(planner.get_reminders())
        if not overdue and not soon:
            return "Напоминания: ближайших сроков нет."
        return (
            f"Напоминание: просрочено заданий — {overdue}; "
            f"срок наступает в ближайшие {REMINDER_DAYS} дн. — {soon}."
        )

    def show_startup_messages(self):
        if self.planner.load_warning:
            messagebox.showwarning("Файл данных", self.planner.load_warning)
        self.show_reminders()

    def show_reminders(self):
        """Окно напоминаний о заданиях с приближающимся сроком."""
        reminders = self.planner.get_reminders()
        if not reminders:
            return
        today = self.planner.today()
        lines = [
            f"• {t.title} ({t.subject}) — срок {t.due_date}, "
            f"осталось дней: {t.days_left(today)}"
            for t in reminders
        ]
        messagebox.showinfo(
            "Напоминание о сроках",
            "Приближаются сроки заданий:\n\n" + "\n".join(lines),
        )

    def sync_with_file(self):
        """Подхватывает изменения, сделанные другой копией программы."""
        try:
            changed = self.planner.reload_if_changed()
        except StorageError as error:
            messagebox.showerror("Ошибка", str(error))
            return False
        if changed:
            self.refresh_all()
            if self.planner.load_warning:
                messagebox.showwarning("Файл данных", self.planner.load_warning)
        return changed

    def on_focus(self, event):
        if event.widget is self.root:
            self.sync_with_file()

    def periodic_update(self):
        """Раз в 30 секунд: обновить данные, статусы и напоминания."""
        self.sync_with_file()
        today = self.planner.today()
        new_day = today != self.last_day
        if new_day:  # наступили новые сутки, программа не перезапускалась
            self.last_day = today
            self.calendar_view.go_to_today()
        self.refresh_all()
        if new_day:
            self.show_reminders()
        self.root.after(UPDATE_INTERVAL_MS, self.periodic_update)

    def reset_filters(self):
        self.search_var.set("")
        self.status_var.set("Все")
        self.priority_var.set("Все")
        self.refresh_table()

    # ---------- действия пользователя ----------
    def run_action(self, action, *args):
        """Выполняет операцию планировщика и показывает ошибки в окне."""
        try:
            action(*args)
        except (ValueError, StorageError) as error:
            messagebox.showerror("Ошибка", str(error))
        finally:
            self.refresh_all()

    def selected_task(self):
        selection = self.tree.selection()
        if not selection:
            messagebox.showwarning(
                "Выбор задания", "Сначала выберите задание в таблице."
            )
            return None
        return self.planner.get_task(int(selection[0]))

    def add_task(self):
        if not self.planner.subjects:
            messagebox.showinfo(
                "Нет предметов", "Сначала добавьте учебный предмет."
            )
            return
        dialog = TaskDialog(
            self.root, self.planner.subject_names(),
            self.planner.today().isoformat(),
        )
        self.root.wait_window(dialog)
        if dialog.result:
            self.run_action(self.planner.add_task, dialog.result)

    def edit_task(self):
        task = self.selected_task()
        if task is None:
            return
        dialog = TaskDialog(
            self.root, self.planner.subject_names(),
            self.planner.today().isoformat(), task,
        )
        self.root.wait_window(dialog)
        if dialog.result:
            self.run_action(self.planner.update_task, task.task_id, dialog.result)

    def delete_task(self):
        task = self.selected_task()
        if task is None:
            return
        if messagebox.askyesno(
            "Подтверждение",
            f"Удалить задание «{task.title}»? Его можно будет восстановить "
            "из корзины.",
        ):
            self.run_action(self.planner.delete_task, task.task_id)

    def toggle_task(self):
        task = self.selected_task()
        if task is not None:
            self.run_action(self.planner.toggle_completed, task.task_id)

    def manage_subjects(self):
        dialog = SubjectsDialog(self.root, self.planner)
        self.root.wait_window(dialog)
        self.refresh_all()

    def show_statistics(self):
        StatsDialog(self.root, self.planner)

    def show_trash(self):
        dialog = TrashDialog(self.root, self.planner)
        self.root.wait_window(dialog)
        self.refresh_all()

    def show_settings(self):
        dialog = SettingsDialog(self.root, self.planner)
        self.root.wait_window(dialog)
        self.refresh_all()

    def export_csv(self):
        path = filedialog.asksaveasfilename(
            title="Экспорт заданий", defaultextension=".csv",
            initialfile="задания.csv", filetypes=[("CSV (Excel)", "*.csv")],
        )
        if not path:
            return
        try:
            self.planner.export_csv(path)
        except StorageError as error:
            messagebox.showerror("Ошибка", str(error))
            return
        messagebox.showinfo("Экспорт", f"Задания сохранены в файл:\n{path}")

    def run(self):
        self.root.mainloop()
