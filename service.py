"""Логика приложения: предметы, задания, поиск, фильтры, нагрузка."""
import calendar
import csv
import math
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, timedelta

from planner.models import PRIORITY_ORDER, StudyTask, Subject
from planner.storage import StorageError

STATUS_FILTERS = (
    "Все", "Выполненные", "Невыполненные", "Просроченные", "Сегодня",
)
PRIORITY_FILTERS = ("Все", "Высокий", "Средний", "Низкий")
REMINDER_DAYS = 2
DAILY_LIMIT_HOURS = 6.0
MIN_DAILY_LIMIT = 1.0
MAX_DAILY_LIMIT = 24.0
MAX_SUBJECT_LENGTH = 60
MAX_TRASH = 50


class StudyPlanner:
    """Управляет предметами и заданиями и сохраняет их через storage.

    Каждое изменение выполняется по схеме «заблокировать файл — прочитать
    свежие данные — применить операцию — записать». Поэтому изменения,
    сделанные в другом запущенном окне программы, не затираются.
    """

    def __init__(self, storage, today_func=date.today):
        self.storage = storage
        self._today_func = today_func
        self.subjects = []
        self.tasks = []
        self.trash = []
        self.settings = {"daily_limit": DAILY_LIMIT_HOURS}
        self.load_warning = ""
        self._save_blocked = False
        self._signature = None
        self.load_data()

    # ---------- загрузка и сохранение ----------
    def today(self):
        return self._today_func()

    def _lock(self):
        locked = getattr(self.storage, "locked", None)
        return locked() if locked else nullcontext()

    def _file_signature(self):
        signature = getattr(self.storage, "signature", None)
        return signature() if signature else None

    @staticmethod
    def _empty_state():
        return {"subjects": [], "tasks": [], "trash": [],
                "settings": {"daily_limit": DAILY_LIMIT_HOURS}}

    @staticmethod
    def _parse(data):
        """Преобразует словари из JSON в объекты; ошибки — исключения."""
        subjects = [Subject.from_dict(item) for item in data["subjects"]]
        tasks = [StudyTask.from_dict(item) for item in data["tasks"]]
        trash = [StudyTask.from_dict(item) for item in data.get("trash", [])]
        for task in tasks + trash:
            task.validate()
        settings = {"daily_limit": DAILY_LIMIT_HOURS}
        limit = data.get("settings", {}).get("daily_limit", DAILY_LIMIT_HOURS)
        if (isinstance(limit, (int, float)) and not isinstance(limit, bool)
                and math.isfinite(limit)
                and MIN_DAILY_LIMIT <= limit <= MAX_DAILY_LIMIT):
            settings["daily_limit"] = float(limit)
        return {"subjects": subjects, "tasks": tasks, "trash": trash,
                "settings": settings}

    def _load_state(self):
        """Читает файл и возвращает (состояние, предупреждение)."""
        data = self.storage.load()  # может бросить StorageError
        warning = getattr(self.storage, "warning", "")
        try:
            state = self._parse(data)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            saved = self.storage.preserve_copy()
            name = saved.name if saved else "—"
            state = self._empty_state()
            warning = (
                f"Файл данных содержит некорректные записи ({error}). "
                f"Копия сохранена: {name}. Начат пустой список."
            )
        return state, warning

    def _apply_state(self, state):
        self.subjects = state["subjects"]
        self.tasks = state["tasks"]
        self.trash = state["trash"]
        self.settings = state["settings"]

    def load_data(self):
        """Загружает данные; ошибки файла не приводят к аварийному выходу."""
        self.load_warning = ""
        self._save_blocked = False
        signature = self._file_signature()
        try:
            state, warning = self._load_state()
        except StorageError as error:
            self._apply_state(self._empty_state())
            self.load_warning = (
                f"{error} Сохранение отключено, чтобы не потерять "
                "ранее записанные данные."
            )
            self._save_blocked = True
            self._signature = signature
            return
        self._apply_state(state)
        self.load_warning = warning
        self._signature = signature

    def reload_if_changed(self):
        """Перечитывает файл, если его изменила другая копия программы."""
        if self._file_signature() != self._signature:
            self.load_data()
            return True
        return False

    def _mutate(self, operation):
        """Выполняет операцию над свежими данными и сохраняет результат."""
        if self._save_blocked:
            raise StorageError(
                "Сохранение отключено: файл данных не удалось прочитать."
            )
        with self._lock():
            state, warning = self._load_state()
            result = operation(state)
            self.storage.save({
                "subjects": [s.to_dict() for s in state["subjects"]],
                "tasks": [t.to_dict() for t in state["tasks"]],
                "trash": [t.to_dict() for t in state["trash"]],
                "settings": state["settings"],
            })
            self._apply_state(state)
            self._signature = self._file_signature()
            if warning:
                self.load_warning = warning
        return result

    @staticmethod
    def _next_task_id(state):
        ids = [t.task_id for t in state["tasks"] + state["trash"]]
        return max(ids, default=0) + 1

    @staticmethod
    def _require_subject_in(state, name):
        if name not in [s.name for s in state["subjects"]]:
            raise ValueError(f"Предмет «{name}» отсутствует в списке дисциплин.")

    # ---------- предметы ----------
    def subject_names(self):
        return [subject.name for subject in self.subjects]

    @staticmethod
    def _check_subject_name(name):
        name = name.strip()
        if not name:
            raise ValueError("Название предмета не может быть пустым.")
        if len(name) > MAX_SUBJECT_LENGTH:
            raise ValueError(
                f"Название предмета не длиннее {MAX_SUBJECT_LENGTH} символов."
            )
        return name

    def add_subject(self, name):
        name = self._check_subject_name(name)

        def operation(state):
            if any(s.name.lower() == name.lower() for s in state["subjects"]):
                raise ValueError("Такой предмет уже существует.")
            new_id = max((s.subject_id for s in state["subjects"]), default=0) + 1
            subject = Subject(subject_id=new_id, name=name)
            state["subjects"].append(subject)
            return subject

        return self._mutate(operation)

    def rename_subject(self, old_name, new_name):
        """Переименовывает предмет и обновляет все его задания."""
        new_name = self._check_subject_name(new_name)

        def operation(state):
            target = next((s for s in state["subjects"] if s.name == old_name), None)
            if target is None:
                raise ValueError("Предмет не найден.")
            if any(s is not target and s.name.lower() == new_name.lower()
                   for s in state["subjects"]):
                raise ValueError("Такой предмет уже существует.")
            target.name = new_name
            for task in state["tasks"] + state["trash"]:
                if task.subject == old_name:
                    task.subject = new_name
            return new_name

        return self._mutate(operation)

    def delete_subject(self, name):
        def operation(state):
            if name not in [s.name for s in state["subjects"]]:
                raise ValueError("Предмет не найден.")
            if any(task.subject == name for task in state["tasks"]):
                raise ValueError(
                    "Нельзя удалить предмет, к которому привязаны задания."
                )
            state["subjects"] = [s for s in state["subjects"] if s.name != name]

        self._mutate(operation)

    # ---------- задания ----------
    def add_task(self, task):
        task.validate()

        def operation(state):
            self._require_subject_in(state, task.subject)
            new_task = replace(task, task_id=self._next_task_id(state))
            state["tasks"].append(new_task)
            return new_task

        return self._mutate(operation)

    def update_task(self, task_id, updated_task):
        updated_task.validate()

        def operation(state):
            self._require_subject_in(state, updated_task.subject)
            for index, task in enumerate(state["tasks"]):
                if task.task_id == task_id:
                    new_task = replace(updated_task, task_id=task_id)
                    state["tasks"][index] = new_task
                    return new_task
            raise ValueError("Задание не найдено.")

        return self._mutate(operation)

    def delete_task(self, task_id):
        """Удаляет задание в корзину (его можно восстановить)."""
        def operation(state):
            for index, task in enumerate(state["tasks"]):
                if task.task_id == task_id:
                    state["trash"].append(state["tasks"].pop(index))
                    del state["trash"][:-MAX_TRASH]
                    return
            raise ValueError("Задание не найдено.")

        self._mutate(operation)

    def restore_task(self, task_id):
        """Возвращает удалённое задание из корзины."""
        def operation(state):
            for index, task in enumerate(state["trash"]):
                if task.task_id == task_id:
                    self._require_subject_in(state, task.subject)
                    state["trash"].pop(index)
                    state["tasks"].append(task)
                    return task
            raise ValueError("Задание в корзине не найдено.")

        return self._mutate(operation)

    def purge_trash(self):
        def operation(state):
            state["trash"] = []

        self._mutate(operation)

    def toggle_completed(self, task_id):
        def operation(state):
            for index, task in enumerate(state["tasks"]):
                if task.task_id == task_id:
                    new_task = replace(task, completed=not task.completed)
                    state["tasks"][index] = new_task
                    return new_task
            raise ValueError("Задание не найдено.")

        return self._mutate(operation)

    def get_task(self, task_id):
        for task in self.tasks:
            if task.task_id == task_id:
                return task
        return None

    # ---------- настройки ----------
    @property
    def daily_limit(self):
        return self.settings.get("daily_limit", DAILY_LIMIT_HOURS)

    def set_daily_limit(self, hours):
        if (isinstance(hours, bool) or not isinstance(hours, (int, float))
                or not math.isfinite(hours)):
            raise ValueError("Максимальная нагрузка должна быть числом.")
        if hours < MIN_DAILY_LIMIT or hours > MAX_DAILY_LIMIT:
            raise ValueError(
                f"Максимальная нагрузка — от {MIN_DAILY_LIMIT:g} до "
                f"{MAX_DAILY_LIMIT:g} ч в день."
            )

        def operation(state):
            state["settings"]["daily_limit"] = float(hours)

        self._mutate(operation)

    # ---------- поиск, фильтрация, сортировка ----------
    def search_tasks(self, query="", tasks=None):
        source = self.tasks if tasks is None else tasks
        query = query.lower().strip()
        if not query:
            return list(source)
        return [
            task for task in source
            if query in task.title.lower()
            or query in task.subject.lower()
            or query in task.description.lower()
        ]

    def is_overdue(self, task):
        return task.is_overdue(self.today())

    def filter_tasks(self, status="Все", priority="Все", tasks=None):
        source = self.tasks if tasks is None else tasks
        today_iso = self.today().isoformat()
        result = []
        for task in source:
            if status == "Выполненные" and not task.completed:
                continue
            if status == "Невыполненные" and task.completed:
                continue
            if status == "Просроченные" and not self.is_overdue(task):
                continue
            if status == "Сегодня" and (
                task.due_date != today_iso or task.completed
            ):
                continue
            if priority != "Все" and task.priority != priority:
                continue
            result.append(task)
        return result

    @staticmethod
    def sort_tasks(tasks):
        """Сначала невыполненные, затем по сроку и по приоритету."""
        return sorted(
            tasks,
            key=lambda t: (
                t.completed,
                t.due_date,
                PRIORITY_ORDER.get(t.priority, 3),
            ),
        )

    def get_view(self, query="", status="Все", priority="Все"):
        """Поиск + фильтры + сортировка: список для таблицы."""
        found = self.search_tasks(query)
        filtered = self.filter_tasks(status, priority, tasks=found)
        return self.sort_tasks(filtered)

    def status_of(self, task):
        if task.completed:
            return "Выполнено"
        if self.is_overdue(task):
            return "Просрочено"
        return "В процессе"

    # ---------- статистика, нагрузка, напоминания ----------
    def get_statistics(self):
        total = len(self.tasks)
        completed = sum(1 for t in self.tasks if t.completed)
        overdue = sum(1 for t in self.tasks if self.is_overdue(t))
        percent = round(completed * 100 / total) if total else 0
        return {
            "total": total,
            "completed": completed,
            "remaining": total - completed,
            "overdue": overdue,
            "percent": percent,
            "spent_hours": sum(t.actual_hours for t in self.tasks),
        }

    def day_workload(self, day):
        """Нагрузка дня: доли времени невыполненных заданий, идущих в этот день."""
        return sum(
            t.share_per_day() for t in self.tasks
            if not t.completed and t.active_on(day)
        )

    def workload(self, start, end):
        """Суммарная нагрузка за период [start; end] включительно."""
        total, day = 0.0, start
        while day <= end:
            total += self.day_workload(day)
            day += timedelta(days=1)
        return total

    def week_workload(self, day):
        monday = day - timedelta(days=day.weekday())
        return self.workload(monday, monday + timedelta(days=6))

    def overdue_tasks(self):
        return self.sort_tasks([t for t in self.tasks if self.is_overdue(t)])

    def overdue_hours(self):
        """Часы, необходимые для ликвидации задолженности по просроченным."""
        return sum(t.remaining_hours() for t in self.overdue_tasks())

    def get_reminders(self, days=REMINDER_DAYS):
        """Невыполненные задания, срок которых наступит в ближайшие days дней."""
        today = self.today()
        soon = [
            t for t in self.tasks
            if not t.completed and 0 <= t.days_left(today) <= days
        ]
        return self.sort_tasks(soon)

    def active_tasks_on(self, day):
        """Задания, над которыми идёт работа в указанный день."""
        return self.sort_tasks([t for t in self.tasks if t.active_on(day)])

    def tasks_on(self, day):
        return self.sort_tasks(
            [t for t in self.tasks if t.due_date == day.isoformat()]
        )

    def month_summary(self, year, month):
        """Сводка по дням месяца для календаря."""
        summary = {}
        last_day = calendar.monthrange(year, month)[1]
        for number in range(1, last_day + 1):
            current = date(year, month, number)
            active = [t for t in self.tasks if t.active_on(current)]
            if not active:
                continue
            summary[number] = {
                "count": len(active),
                "hours": sum(
                    t.share_per_day() for t in active if not t.completed
                ),
                "overdue": any(
                    t.due_day() == current and self.is_overdue(t) for t in active
                ),
            }
        return summary

    def subject_statistics(self):
        """Статистика по предметам: задания, процент, часы, задолженность."""
        rows = []
        for subject in self.subjects:
            items = [t for t in self.tasks if t.subject == subject.name]
            done = sum(1 for t in items if t.completed)
            rows.append({
                "subject": subject.name,
                "total": len(items),
                "completed": done,
                "percent": round(done * 100 / len(items)) if items else 0,
                "remaining_hours": sum(
                    t.remaining_hours() for t in items if not t.completed
                ),
                "spent_hours": sum(t.actual_hours for t in items),
                "overdue": sum(1 for t in items if self.is_overdue(t)),
            })
        return rows

    # ---------- экспорт ----------
    def export_csv(self, file_path):
        """Сохраняет задания в CSV (открывается в Excel)."""
        header = [
            "№", "Задание", "Предмет", "Описание", "Начало работы", "Срок",
            "Приоритет", "Время, ч", "Затрачено, ч", "Статус",
        ]
        try:
            with open(file_path, "w", encoding="utf-8-sig", newline="") as file:
                writer = csv.writer(file, delimiter=";")
                writer.writerow(header)
                for t in self.sort_tasks(self.tasks):
                    writer.writerow([
                        t.task_id, t.title, t.subject, t.description,
                        t.start_date, t.due_date, t.priority,
                        f"{t.estimated_hours:g}", f"{t.actual_hours:g}",
                        self.status_of(t),
                    ])
        except OSError as error:
            raise StorageError(f"Не удалось сохранить файл: {error}") from error
