"""Логика приложения: предметы, задания, поиск, фильтры, нагрузка."""
import calendar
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
MAX_SUBJECT_LENGTH = 60


class StudyPlanner:
    """Управляет списками предметов и заданий и сохраняет их через storage."""

    def __init__(self, storage, today_func=date.today):
        self.storage = storage
        self._today_func = today_func
        self.subjects = []
        self.tasks = []
        self.load_warning = ""
        self._save_blocked = False
        self.load_data()

    # ---------- загрузка и сохранение ----------
    def today(self):
        return self._today_func()

    def load_data(self):
        """Загружает данные; ошибки файла не приводят к аварийному выходу."""
        self.load_warning = ""
        self._save_blocked = False
        try:
            data = self.storage.load()
        except StorageError as error:
            self.subjects, self.tasks = [], []
            self.load_warning = (
                f"{error} Сохранение отключено, чтобы не потерять "
                "ранее записанные данные."
            )
            self._save_blocked = True
            return
        self.load_warning = getattr(self.storage, "warning", "")
        try:
            subjects = [Subject.from_dict(item) for item in data["subjects"]]
            tasks = [StudyTask.from_dict(item) for item in data["tasks"]]
            for task in tasks:
                task.validate()
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            saved = self.storage.preserve_copy()
            name = saved.name if saved else "—"
            self.subjects, self.tasks = [], []
            self.load_warning = (
                f"Файл данных содержит некорректные записи ({error}). "
                f"Копия сохранена: {name}. Начат пустой список."
            )
            return
        self.subjects, self.tasks = subjects, tasks

    def _persist(self, subjects, tasks):
        """Сохраняет новое состояние и только после успеха применяет его."""
        if self._save_blocked:
            raise StorageError(
                "Сохранение отключено: файл данных не удалось прочитать."
            )
        self.storage.save({
            "subjects": [s.to_dict() for s in subjects],
            "tasks": [t.to_dict() for t in tasks],
        })
        self.subjects, self.tasks = subjects, tasks

    # ---------- предметы ----------
    def subject_names(self):
        return [subject.name for subject in self.subjects]

    def add_subject(self, name):
        name = name.strip()
        if not name:
            raise ValueError("Название предмета не может быть пустым.")
        if len(name) > MAX_SUBJECT_LENGTH:
            raise ValueError(
                f"Название предмета не длиннее {MAX_SUBJECT_LENGTH} символов."
            )
        if any(s.name.lower() == name.lower() for s in self.subjects):
            raise ValueError("Такой предмет уже существует.")
        new_id = max((s.subject_id for s in self.subjects), default=0) + 1
        subject = Subject(subject_id=new_id, name=name)
        self._persist(self.subjects + [subject], self.tasks)
        return subject

    def delete_subject(self, name):
        if name not in self.subject_names():
            raise ValueError("Предмет не найден.")
        if any(task.subject == name for task in self.tasks):
            raise ValueError(
                "Нельзя удалить предмет, к которому привязаны задания."
            )
        remaining = [s for s in self.subjects if s.name != name]
        self._persist(remaining, self.tasks)

    def _require_subject(self, name):
        if name not in self.subject_names():
            raise ValueError(f"Предмет «{name}» отсутствует в списке дисциплин.")

    # ---------- задания ----------
    def add_task(self, task):
        task.validate()
        self._require_subject(task.subject)
        new_id = max((t.task_id for t in self.tasks), default=0) + 1
        new_task = replace(task, task_id=new_id)
        self._persist(self.subjects, self.tasks + [new_task])
        return new_task

    def update_task(self, task_id, updated_task):
        updated_task.validate()
        self._require_subject(updated_task.subject)
        for index, task in enumerate(self.tasks):
            if task.task_id == task_id:
                new_task = replace(updated_task, task_id=task_id)
                new_tasks = list(self.tasks)
                new_tasks[index] = new_task
                self._persist(self.subjects, new_tasks)
                return new_task
        raise ValueError("Задание не найдено.")

    def delete_task(self, task_id):
        remaining = [t for t in self.tasks if t.task_id != task_id]
        if len(remaining) == len(self.tasks):
            raise ValueError("Задание не найдено.")
        self._persist(self.subjects, remaining)

    def toggle_completed(self, task_id):
        for index, task in enumerate(self.tasks):
            if task.task_id == task_id:
                new_task = replace(task, completed=not task.completed)
                new_tasks = list(self.tasks)
                new_tasks[index] = new_task
                self._persist(self.subjects, new_tasks)
                return new_task
        raise ValueError("Задание не найдено.")

    def get_task(self, task_id):
        for task in self.tasks:
            if task.task_id == task_id:
                return task
        return None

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
        }

    def workload(self, start, end):
        """Суммарное время невыполненных заданий со сроком в [start; end]."""
        return sum(
            t.estimated_hours for t in self.tasks
            if not t.completed and start <= t.due_day() <= end
        )

    def day_workload(self, day):
        return self.workload(day, day)

    def week_workload(self, day):
        monday = day - timedelta(days=day.weekday())
        return self.workload(monday, monday + timedelta(days=6))

    def get_reminders(self, days=REMINDER_DAYS):
        """Невыполненные задания, срок которых наступит в ближайшие days дней."""
        today = self.today()
        soon = [
            t for t in self.tasks
            if not t.completed and 0 <= t.days_left(today) <= days
        ]
        return self.sort_tasks(soon)

    def tasks_on(self, day):
        return self.sort_tasks(
            [t for t in self.tasks if t.due_date == day.isoformat()]
        )

    def month_summary(self, year, month):
        """Сводка по дням месяца для календаря."""
        summary = {}
        last_day = calendar.monthrange(year, month)[1]
        for task in self.tasks:
            due = task.due_day()
            if due.year != year or due.month != month or due.day > last_day:
                continue
            item = summary.setdefault(
                due.day, {"count": 0, "hours": 0.0, "overdue": False}
            )
            item["count"] += 1
            if not task.completed:
                item["hours"] += task.estimated_hours
            if self.is_overdue(task):
                item["overdue"] = True
        return summary
