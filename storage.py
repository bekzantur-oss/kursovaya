"""Хранение данных в JSON-файле с защитой от потери информации."""
import json
import os
import shutil
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


class StorageError(Exception):
    """Ошибка чтения или записи файла данных."""


def empty_data():
    """Возвращает пустую структуру данных."""
    return {"subjects": [], "tasks": [], "trash": [], "settings": {}}


class JsonStorage:
    """Чтение и запись данных планировщика в формате JSON.

    * запись выполняется через временный файл и атомарную замену;
    * перед заменой создаются две резервные копии (.bak и .bak2);
    * повреждённые файлы не удаляются: их копии сохраняются рядом;
    * блокировка (.lock) не даёт двум запущенным копиям программы
      одновременно изменять файл.
    """

    def __init__(self, file_path, lock_timeout=5.0):
        self.file_path = Path(file_path)
        self.lock_timeout = lock_timeout
        self.warning = ""

    # ---------- пути ----------
    def _sibling(self, suffix):
        return self.file_path.with_name(self.file_path.name + suffix)

    @property
    def backup_path(self):
        return self._sibling(".bak")

    @property
    def backup2_path(self):
        return self._sibling(".bak2")

    @property
    def temp_path(self):
        return self._sibling(".tmp")

    @property
    def lock_path(self):
        return self._sibling(".lock")

    # ---------- блокировка и контроль изменений ----------
    def signature(self):
        """Отпечаток файла (время изменения, размер) или None, если файла нет."""
        try:
            info = self.file_path.stat()
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size)

    @contextmanager
    def locked(self):
        """Межпроцессная блокировка на время «прочитать — изменить — записать»."""
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise StorageError(f"Не удалось подготовить папку данных: {error}") from error
        deadline = time.monotonic() + self.lock_timeout
        while True:
            try:
                descriptor = os.open(
                    self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                )
                os.close(descriptor)
                break
            except FileExistsError:
                self._break_stale_lock()
                if time.monotonic() >= deadline:
                    raise StorageError(
                        "Файл данных занят другой копией программы. "
                        "Повторите действие через несколько секунд."
                    ) from None
                time.sleep(0.05)
            except OSError as error:
                raise StorageError(f"Не удалось заблокировать файл данных: {error}") from error
        try:
            yield
        finally:
            try:
                self.lock_path.unlink()
            except OSError:
                pass

    def _break_stale_lock(self, max_age=30.0):
        """Удаляет «зависшую» блокировку (программа завершилась аварийно)."""
        try:
            age = time.time() - self.lock_path.stat().st_mtime
            if age > max_age:
                self.lock_path.unlink()
        except OSError:
            pass

    # ---------- чтение ----------
    @staticmethod
    def _read(path):
        """Читает JSON и проверяет структуру; при ошибке бросает ValueError."""
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise ValueError("корневой элемент должен быть объектом")
        for key in ("subjects", "tasks", "trash"):
            if not isinstance(data.setdefault(key, []), list):
                raise ValueError(f"раздел {key} должен быть списком")
        if not isinstance(data.setdefault("settings", {}), dict):
            raise ValueError("раздел settings должен быть объектом")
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

    def preserve_copy(self, path=None, label="broken"):
        """Сохраняет копию файла рядом с ним; возвращает путь копии или None."""
        path = Path(path) if path else self.file_path
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = path.with_name(f"{path.name}.{label}-{stamp}")
        try:
            shutil.copy2(path, target)
        except OSError:
            return None
        return target

    def _recover(self, reason):
        """Основной файл повреждён: копия, затем .bak, затем .bak2."""
        notes = [f"Файл данных повреждён ({reason})."]
        saved = self.preserve_copy(self.file_path)
        if saved is not None:
            notes.append(f"Копия сохранена: {saved.name}.")
        for path, title in ((self.backup_path, "резервной копии"),
                            (self.backup2_path, "резервной копии 2")):
            if not path.exists():
                continue
            try:
                data = self._read(path)
            except (OSError, ValueError):
                copy = self.preserve_copy(path)
                name = f" Копия: {copy.name}." if copy else ""
                notes.append(f"{path.name} тоже повреждён.{name}")
                continue
            notes.append(f"Данные восстановлены из {title} ({path.name}).")
            self.warning = " ".join(notes)
            self._write_repaired(data)
            return data
        notes.append("Резервных копий нет или они повреждены, начат пустой список.")
        self.warning = " ".join(notes)
        data = empty_data()
        self._write_repaired(data)
        return data

    def _write_repaired(self, data):
        """Записывает восстановленные данные в основной файл (если получится)."""
        try:
            self.save(data)
        except StorageError:
            pass

    def _is_valid(self, path):
        try:
            self._read(path)
        except (OSError, ValueError):
            return False
        return True

    # ---------- запись ----------
    def save(self, data):
        """Записывает данные атомарно; при ошибке бросает StorageError."""
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.temp_path, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
            if self.file_path.exists() and self._is_valid(self.file_path):
                if self.backup_path.exists() and self._is_valid(self.backup_path):
                    shutil.copy2(self.backup_path, self.backup2_path)
                shutil.copy2(self.file_path, self.backup_path)
            os.replace(self.temp_path, self.file_path)
        except (OSError, TypeError, ValueError) as error:
            try:
                if self.temp_path.exists():
                    self.temp_path.unlink()
            except OSError:
                pass
            raise StorageError(f"Не удалось сохранить данные: {error}") from error
