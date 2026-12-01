"""Хранение данных в JSON-файле с защитой от потери информации."""
import json
import os
import shutil
from datetime import datetime
from pathlib import Path


class StorageError(Exception):
    """Ошибка чтения или записи файла данных."""


def empty_data():
    """Возвращает пустую структуру данных."""
    return {"subjects": [], "tasks": []}


class JsonStorage:
    """Чтение и запись данных планировщика в формате JSON.

    Запись выполняется через временный файл; перед заменой основного файла
    создаётся резервная копия. Повреждённый файл не затирается: его копия
    сохраняется рядом, а данные восстанавливаются из резервной копии.
    """

    def __init__(self, file_path):
        self.file_path = Path(file_path)
        self.warning = ""

    @property
    def backup_path(self):
        return self.file_path.with_name(self.file_path.name + ".bak")

    @property
    def temp_path(self):
        return self.file_path.with_name(self.file_path.name + ".tmp")

    @staticmethod
    def _read(path):
        """Читает JSON и проверяет структуру; при ошибке бросает ValueError."""
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise ValueError("корневой элемент должен быть объектом")
        subjects = data.setdefault("subjects", [])
        tasks = data.setdefault("tasks", [])
        if not isinstance(subjects, list) or not isinstance(tasks, list):
            raise ValueError("разделы subjects и tasks должны быть списками")
        return data

    def load(self):
        """Загружает данные. Отсутствующий файл даёт пустую структуру."""
        self.warning = ""
        if not self.file_path.exists():
            return empty_data()
        try:
            return self._read(self.file_path)
        except OSError as error:
            raise StorageError(
                f"Нет доступа к файлу данных «{self.file_path.name}»: {error}"
            ) from error
        except ValueError as error:  # JSONDecodeError — подкласс ValueError
            return self._recover(str(error))

    def preserve_copy(self, label="broken"):
        """Сохраняет копию текущего файла данных; возвращает её путь."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.file_path.with_name(
            f"{self.file_path.name}.{label}-{stamp}"
        )
        try:
            shutil.copy2(self.file_path, target)
        except OSError:
            return None
        return target

    def _recover(self, reason):
        """Обрабатывает повреждённый файл: копия + восстановление из .bak."""
        saved = self.preserve_copy()
        note = f"Файл данных повреждён ({reason})."
        if saved is not None:
            note += f" Копия сохранена: {saved.name}."
        if self.backup_path.exists():
            try:
                data = self._read(self.backup_path)
            except (OSError, ValueError):
                data = None
            if data is not None:
                self.warning = note + " Данные восстановлены из резервной копии."
                return data
        self.warning = note + " Резервной копии нет, начат пустой список."
        return empty_data()

    def _is_valid(self, path):
        try:
            self._read(path)
        except (OSError, ValueError):
            return False
        return True

    def save(self, data):
        """Записывает данные атомарно; при ошибке бросает StorageError."""
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.temp_path, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            if self.file_path.exists() and self._is_valid(self.file_path):
                shutil.copy2(self.file_path, self.backup_path)
            os.replace(self.temp_path, self.file_path)
        except (OSError, TypeError, ValueError) as error:
            try:
                if self.temp_path.exists():
                    self.temp_path.unlink()
            except OSError:
                pass
            raise StorageError(
                f"Не удалось сохранить данные: {error}"
            ) from error
