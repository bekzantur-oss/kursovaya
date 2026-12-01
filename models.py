"""Модели данных: учебный предмет и учебное задание."""
from dataclasses import dataclass
from datetime import date, datetime

PRIORITIES = ("Низкий", "Средний", "Высокий")
PRIORITY_ORDER = {"Высокий": 0, "Средний": 1, "Низкий": 2}
MIN_YEAR = 2020
MAX_YEAR = 2100
MAX_HOURS = 24.0


@dataclass
class Subject:
    """Учебный предмет (дисциплина)."""

    subject_id: int
    name: str

    def to_dict(self):
        return {"subject_id": self.subject_id, "name": self.name}

    @staticmethod
    def from_dict(data):
        return Subject(subject_id=data["subject_id"], name=data["name"])


@dataclass
class StudyTask:
    """Учебное задание с сроком, приоритетом и оценкой трудоёмкости."""

    task_id: int
    title: str
    subject: str
    description: str
    due_date: str
    priority: str = "Средний"
    estimated_hours: float = 1.0
    completed: bool = False

    def validate(self):
        """Проверяет корректность всех полей; при ошибке бросает ValueError."""
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("Название задания не может быть пустым.")
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise ValueError("Необходимо указать предмет.")
        task_date = self._parse_date(self.due_date)
        if task_date.year < MIN_YEAR or task_date.year > MAX_YEAR:
            raise ValueError(
                f"Год должен находиться в диапазоне от {MIN_YEAR} до {MAX_YEAR}."
            )
        if self.priority not in PRIORITIES:
            raise ValueError("Некорректный приоритет.")
        hours = self.estimated_hours
        if isinstance(hours, bool) or not isinstance(hours, (int, float)):
            raise ValueError("Время выполнения должно быть числом.")
        if hours <= 0 or hours > MAX_HOURS:
            raise ValueError(
                f"Время выполнения должно быть больше 0 и не более {MAX_HOURS:g} ч."
            )

    @staticmethod
    def _parse_date(value):
        """Строго разбирает дату в формате ГГГГ-ММ-ДД."""
        message = "Введите существующую дату в формате ГГГГ-ММ-ДД."
        if not isinstance(value, str):
            raise ValueError(message)
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError(message) from None
        if parsed.isoformat() != value:
            raise ValueError(message)
        return parsed

    def due_day(self):
        """Возвращает срок выполнения как объект date."""
        return date.fromisoformat(self.due_date)

    def is_overdue(self, today=None):
        """Задание просрочено, если оно не выполнено, а срок уже прошёл."""
        if self.completed:
            return False
        today = today or date.today()
        return self.due_day() < today

    def days_left(self, today=None):
        """Сколько дней осталось до срока (отрицательное — просрочка)."""
        today = today or date.today()
        return (self.due_day() - today).days

    def to_dict(self):
        return {
            "task_id": self.task_id,
            "title": self.title,
            "subject": self.subject,
            "description": self.description,
            "due_date": self.due_date,
            "priority": self.priority,
            "estimated_hours": self.estimated_hours,
            "completed": self.completed,
        }

    @staticmethod
    def from_dict(data):
        return StudyTask(
            task_id=data["task_id"],
            title=data["title"],
            subject=data["subject"],
            description=data.get("description", ""),
            due_date=data["due_date"],
            priority=data.get("priority", "Средний"),
            estimated_hours=data.get("estimated_hours", 1.0),
            completed=data.get("completed", False),
        )
