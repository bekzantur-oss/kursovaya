"""Автоматизированные тесты логики планировщика (unittest)."""
import csv
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path

from planner.models import StudyTask
from planner.service import StudyPlanner
from planner.storage import JsonStorage, StorageError

TODAY = date(2026, 11, 30)  # понедельник


def make_task(title="Тестовое задание", subject="Python",
              due_date="2026-12-20", priority="Средний", hours=1.0,
              description="Описание теста", completed=False,
              start_date="", actual_hours=0.0):
    return StudyTask(
        task_id=0, title=title, subject=subject, description=description,
        due_date=due_date, priority=priority, estimated_hours=hours,
        completed=completed, start_date=start_date, actual_hours=actual_hours,
    )


class PlannerTestCase(unittest.TestCase):
    """Общая подготовка: временная папка, хранилище, два предмета."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.file_path = Path(self.temp_dir.name) / "data.json"
        self.planner = self.new_planner()
        self.planner.add_subject("Python")
        self.planner.add_subject("Математика")

    def tearDown(self):
        self.temp_dir.cleanup()

    def new_planner(self):
        return StudyPlanner(JsonStorage(self.file_path), today_func=lambda: TODAY)


class SubjectTests(PlannerTestCase):
    def test_add_subject(self):
        self.planner.add_subject("Базы данных")
        self.assertIn("Базы данных", self.planner.subject_names())

    def test_duplicate_subject_rejected(self):
        with self.assertRaises(ValueError):
            self.planner.add_subject("python")  # без учёта регистра
        self.assertEqual(len(self.planner.subjects), 2)

    def test_empty_subject_rejected(self):
        with self.assertRaises(ValueError):
            self.planner.add_subject("   ")

    def test_delete_subject_with_tasks_forbidden(self):
        self.planner.add_task(make_task())
        with self.assertRaises(ValueError):
            self.planner.delete_subject("Python")
        self.assertIn("Python", self.planner.subject_names())

    def test_delete_subject_without_tasks(self):
        self.planner.delete_subject("Математика")
        self.assertNotIn("Математика", self.planner.subject_names())


class TaskTests(PlannerTestCase):
    def test_add_task(self):
        task = self.planner.add_task(make_task())
        self.assertEqual(len(self.planner.tasks), 1)
        self.assertEqual(task.title, "Тестовое задание")

    def test_ids_are_unique(self):
        first = self.planner.add_task(make_task(title="Первое"))
        second = self.planner.add_task(make_task(title="Второе"))
        self.assertNotEqual(first.task_id, second.task_id)

    def test_add_task_unknown_subject(self):
        with self.assertRaises(ValueError):
            self.planner.add_task(make_task(subject="Физика"))
        self.assertEqual(len(self.planner.tasks), 0)

    def test_update_task_unknown_subject(self):
        task = self.planner.add_task(make_task())
        with self.assertRaises(ValueError):
            self.planner.update_task(task.task_id, make_task(subject="Физика"))
        self.assertEqual(self.planner.get_task(task.task_id).subject, "Python")

    def test_update_task(self):
        task = self.planner.add_task(make_task())
        self.planner.update_task(
            task.task_id, make_task(title="Новое название", subject="Математика")
        )
        updated = self.planner.get_task(task.task_id)
        self.assertEqual(updated.title, "Новое название")
        self.assertEqual(updated.subject, "Математика")

    def test_update_missing_task(self):
        with self.assertRaises(ValueError):
            self.planner.update_task(999, make_task())

    def test_delete_task(self):
        task = self.planner.add_task(make_task())
        self.planner.delete_task(task.task_id)
        self.assertEqual(len(self.planner.tasks), 0)

    def test_delete_missing_task(self):
        with self.assertRaises(ValueError):
            self.planner.delete_task(999)

    def test_toggle_completed(self):
        task = self.planner.add_task(make_task())
        self.planner.toggle_completed(task.task_id)
        self.assertTrue(self.planner.get_task(task.task_id).completed)
        self.planner.toggle_completed(task.task_id)
        self.assertFalse(self.planner.get_task(task.task_id).completed)


class ValidationTests(unittest.TestCase):
    def test_invalid_dates(self):
        for bad in ("не дата", "2026-15-40", "2026-1-5", "20261220", ""):
            with self.subTest(date=bad):
                with self.assertRaises(ValueError):
                    make_task(due_date=bad).validate()

    def test_year_out_of_range(self):
        with self.assertRaises(ValueError):
            make_task(due_date="1999-01-01").validate()

    def test_empty_title(self):
        with self.assertRaises(ValueError):
            make_task(title="  ").validate()

    def test_invalid_priority(self):
        with self.assertRaises(ValueError):
            make_task(priority="Срочный").validate()

    def test_invalid_hours(self):
        for bad in (0, -1, 25, "два", True):
            with self.subTest(hours=bad):
                with self.assertRaises(ValueError):
                    make_task(hours=bad).validate()

    def test_valid_task_passes(self):
        make_task(hours=2.5).validate()


class SearchFilterTests(PlannerTestCase):
    def setUp(self):
        super().setUp()
        add = self.planner.add_task
        self.a = add(make_task("Практика Python", "Python", "2026-11-25",
                               "Высокий"))
        self.b = add(make_task("Доклад", "Математика", "2026-11-30", "Средний"))
        self.c = add(make_task("Тест", "Python", "2026-12-05", "Низкий",
                               completed=True))
        self.d = add(make_task("Эссе", "Математика", "2026-12-05", "Высокий",
                               description="про ПРЕДЕЛЫ"))

    def titles(self, tasks):
        return sorted(t.title for t in tasks)

    def test_search_ignores_case_and_checks_all_fields(self):
        self.assertEqual(len(self.planner.search_tasks("PYTHON")), 2)
        found = self.planner.search_tasks("пределы")
        self.assertEqual(self.titles(found), ["Эссе"])
        self.assertEqual(self.planner.search_tasks("нет такого"), [])

    def test_filter_by_status(self):
        done = self.planner.filter_tasks("Выполненные")
        self.assertEqual(self.titles(done), ["Тест"])
        open_ = self.planner.filter_tasks("Невыполненные")
        self.assertEqual(len(open_), 3)
        today = self.planner.filter_tasks("Сегодня")
        self.assertEqual(self.titles(today), ["Доклад"])

    def test_filter_by_priority(self):
        high = self.planner.filter_tasks(priority="Высокий")
        self.assertEqual(self.titles(high), ["Практика Python", "Эссе"])

    def test_overdue_filter_and_detection(self):
        overdue = self.planner.filter_tasks("Просроченные")
        self.assertEqual(self.titles(overdue), ["Практика Python"])
        self.assertFalse(self.planner.is_overdue(self.b))  # срок сегодня
        self.assertFalse(self.planner.is_overdue(self.c))  # выполнено

    def test_completed_task_is_never_overdue(self):
        old_done = make_task(due_date="2026-01-01", completed=True)
        self.assertFalse(old_done.is_overdue(TODAY))

    def test_sort_order(self):
        ordered = self.planner.get_view()
        self.assertEqual(
            [t.title for t in ordered],
            ["Практика Python", "Доклад", "Эссе", "Тест"],
        )

    def test_combined_view(self):
        view = self.planner.get_view("python", "Невыполненные", "Высокий")
        self.assertEqual(self.titles(view), ["Практика Python"])

    def test_statistics(self):
        stats = self.planner.get_statistics()
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["completed"], 1)
        self.assertEqual(stats["remaining"], 3)
        self.assertEqual(stats["overdue"], 1)
        self.assertEqual(stats["percent"], 25)

    def test_statistics_empty(self):
        empty = StudyPlanner(
            JsonStorage(Path(self.temp_dir.name) / "other.json"),
            today_func=lambda: TODAY,
        )
        self.assertEqual(empty.get_statistics()["percent"], 0)


class WorkloadTests(PlannerTestCase):
    def setUp(self):
        super().setUp()
        add = self.planner.add_task
        add(make_task("А", due_date="2026-11-30", hours=2))   # сегодня
        add(make_task("Б", due_date="2026-12-02", hours=3))   # эта неделя
        add(make_task("В", due_date="2026-12-07", hours=4))   # следующая неделя
        add(make_task("Г", due_date="2026-12-01", hours=5, completed=True))

    def test_day_workload(self):
        self.assertEqual(self.planner.day_workload(TODAY), 2)

    def test_week_workload_ignores_completed_and_other_weeks(self):
        self.assertEqual(self.planner.week_workload(TODAY), 5)

    def test_reminders(self):
        titles = [t.title for t in self.planner.get_reminders(days=2)]
        self.assertEqual(titles, ["А", "Б"])
        self.assertEqual(
            [t.title for t in self.planner.get_reminders(days=0)], ["А"]
        )

    def test_month_summary(self):
        summary = self.planner.month_summary(2026, 12)
        self.assertEqual(summary[2]["count"], 1)
        self.assertEqual(summary[1]["hours"], 0)  # выполнено — не в нагрузке


class StorageTests(PlannerTestCase):
    def test_save_and_reload(self):
        self.planner.add_task(make_task())
        reloaded = self.new_planner()
        self.assertEqual(len(reloaded.tasks), 1)
        self.assertEqual(reloaded.tasks[0].title, "Тестовое задание")
        self.assertEqual(reloaded.tasks[0].estimated_hours, 1.0)

    def test_missing_file_gives_empty_data(self):
        planner = StudyPlanner(
            JsonStorage(Path(self.temp_dir.name) / "none.json"),
            today_func=lambda: TODAY,
        )
        self.assertEqual((planner.subjects, planner.tasks), ([], []))
        self.assertEqual(planner.load_warning, "")

    def test_old_format_without_hours_loads(self):
        data = {
            "subjects": [{"subject_id": 1, "name": "Python"}],
            "tasks": [{"task_id": 1, "title": "Старое", "subject": "Python",
                       "due_date": "2026-12-20"}],
        }
        self.file_path.write_text(json.dumps(data), encoding="utf-8")
        planner = self.new_planner()
        self.assertEqual(planner.tasks[0].estimated_hours, 1.0)

    def test_corrupted_file_restored_from_backup(self):
        self.planner.add_task(make_task())  # второе сохранение создаёт .bak
        self.file_path.write_text("{ это не JSON", encoding="utf-8")
        planner = self.new_planner()
        self.assertEqual(len(planner.subjects), 2)
        self.assertIn("восстановлены", planner.load_warning)
        copies = list(Path(self.temp_dir.name).glob("data.json.broken-*"))
        self.assertEqual(len(copies), 1)  # повреждённый файл сохранён

    def test_corrupted_file_without_backup_does_not_crash(self):
        path = Path(self.temp_dir.name) / "bad.json"
        path.write_text("[1, 2, 3]", encoding="utf-8")
        planner = StudyPlanner(JsonStorage(path), today_func=lambda: TODAY)
        self.assertEqual(planner.tasks, [])
        self.assertIn("повреждён", planner.load_warning)
        self.assertTrue(list(Path(self.temp_dir.name).glob("bad.json.broken-*")))

    def test_invalid_records_are_preserved_in_copy(self):
        path = Path(self.temp_dir.name) / "recs.json"
        data = {"subjects": [], "tasks": [{"task_id": 1, "title": "Без даты"}]}
        path.write_text(json.dumps(data), encoding="utf-8")
        planner = StudyPlanner(JsonStorage(path), today_func=lambda: TODAY)
        self.assertEqual(planner.tasks, [])
        self.assertIn("некорректные записи", planner.load_warning)
        self.assertTrue(list(Path(self.temp_dir.name).glob("recs.json.broken-*")))

    def test_unreadable_file_blocks_saving(self):
        class UnreadableStorage:
            warning = ""

            def load(self):
                raise StorageError("Нет доступа к файлу данных.")

            def save(self, data):
                raise AssertionError("сохранение не должно вызываться")

        planner = StudyPlanner(UnreadableStorage(), today_func=lambda: TODAY)
        self.assertIn("Сохранение отключено", planner.load_warning)
        with self.assertRaises(StorageError):
            planner.add_subject("Python")

    def test_save_failure_keeps_previous_state(self):
        planner = self.planner

        def broken_save(data):
            raise StorageError("диск недоступен")

        planner.storage.save = broken_save
        with self.assertRaises(StorageError):
            planner.add_task(make_task())
        self.assertEqual(planner.tasks, [])  # состояние не изменилось
        self.assertEqual(len(self.new_planner().tasks), 0)


class NanAndNumberTests(PlannerTestCase):
    def test_nan_and_infinity_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(hours=bad):
                with self.assertRaises(ValueError):
                    make_task(hours=bad).validate()
                with self.assertRaises(ValueError):
                    self.planner.add_task(make_task(hours=bad))
        self.assertEqual(self.planner.tasks, [])

    def test_nan_in_actual_hours_rejected(self):
        with self.assertRaises(ValueError):
            make_task(actual_hours=float("nan")).validate()
        with self.assertRaises(ValueError):
            make_task(actual_hours=-1).validate()

    def test_storage_refuses_to_write_nan(self):
        with self.assertRaises(StorageError):
            self.planner.storage.save({"subjects": [], "tasks": [],
                                       "bad": float("nan")})

    def test_nan_in_file_is_treated_as_corrupted_record(self):
        data = {"subjects": [{"subject_id": 1, "name": "Python"}],
                "tasks": [{"task_id": 1, "title": "NaN", "subject": "Python",
                           "due_date": "2026-12-20",
                           "estimated_hours": float("nan")}]}
        path = Path(self.temp_dir.name) / "nan.json"
        path.write_text(json.dumps(data), encoding="utf-8")  # пишет NaN
        planner = StudyPlanner(JsonStorage(path), today_func=lambda: TODAY)
        self.assertEqual(planner.tasks, [])
        self.assertIn("некорректные записи", planner.load_warning)


class DistributedWorkloadTests(PlannerTestCase):
    def test_hours_spread_over_days(self):
        self.planner.add_task(make_task(
            "Курсовая", due_date="2026-12-09", hours=20,
            start_date="2026-11-30"))
        for day in (date(2026, 11, 30), date(2026, 12, 3), date(2026, 12, 9)):
            self.assertAlmostEqual(self.planner.day_workload(day), 2.0)
        self.assertEqual(self.planner.day_workload(date(2026, 12, 10)), 0)
        self.assertEqual(self.planner.day_workload(date(2026, 11, 29)), 0)
        self.assertAlmostEqual(self.planner.week_workload(TODAY), 14.0)

    def test_without_start_date_all_hours_on_due_day(self):
        self.planner.add_task(make_task(due_date="2026-12-02", hours=3))
        self.assertEqual(self.planner.day_workload(date(2026, 12, 2)), 3)
        self.assertEqual(self.planner.day_workload(date(2026, 12, 1)), 0)

    def test_spent_time_reduces_workload(self):
        self.planner.add_task(make_task(
            due_date="2026-12-09", hours=20, actual_hours=10,
            start_date="2026-11-30"))
        self.assertAlmostEqual(self.planner.day_workload(TODAY), 1.0)

    def test_completed_task_has_no_workload(self):
        self.planner.add_task(make_task(
            due_date="2026-12-09", hours=20, start_date="2026-11-30",
            completed=True))
        self.assertEqual(self.planner.day_workload(TODAY), 0)

    def test_start_after_due_rejected(self):
        with self.assertRaises(ValueError):
            make_task(due_date="2026-12-01", start_date="2026-12-05").validate()

    def test_month_summary_uses_distribution(self):
        self.planner.add_task(make_task(
            due_date="2026-12-04", hours=8, start_date="2026-12-01"))
        summary = self.planner.month_summary(2026, 12)
        self.assertEqual([d for d in summary if d <= 4], [1, 2, 3, 4])
        self.assertAlmostEqual(summary[2]["hours"], 2.0)


class DebtAndClockTests(PlannerTestCase):
    def test_overdue_hours(self):
        add = self.planner.add_task
        add(make_task("Долг 1", due_date="2026-11-10", hours=3))
        add(make_task("Долг 2", due_date="2026-11-20", hours=2, actual_hours=1))
        add(make_task("Сегодня", due_date="2026-11-30", hours=5))
        add(make_task("Сделано", due_date="2026-11-01", hours=7, completed=True))
        self.assertEqual(self.planner.overdue_hours(), 4)
        self.assertEqual(len(self.planner.overdue_tasks()), 2)

    def test_status_and_reminders_follow_the_clock(self):
        clock = [date(2026, 11, 30)]
        planner = StudyPlanner(JsonStorage(self.file_path),
                               today_func=lambda: clock[0])
        task = planner.add_task(make_task(due_date="2026-12-01", hours=2))
        self.assertEqual(planner.status_of(task), "В процессе")
        self.assertEqual(len(planner.get_reminders()), 1)
        self.assertEqual(planner.overdue_hours(), 0)
        clock[0] = date(2026, 12, 2)  # прошли сутки, перезапуска не было
        self.assertEqual(planner.status_of(task), "Просрочено")
        self.assertEqual(planner.get_reminders(), [])
        self.assertEqual(planner.overdue_hours(), 2)
        self.assertEqual(planner.get_statistics()["overdue"], 1)


class TwoInstancesTests(PlannerTestCase):
    def setUp(self):
        super().setUp()
        self.other = self.new_planner()

    def test_changes_of_both_windows_are_kept(self):
        self.planner.add_task(make_task("Из окна A"))
        self.other.add_task(make_task("Из окна B"))  # окно B не знало про A
        fresh = self.new_planner()
        self.assertEqual(sorted(t.title for t in fresh.tasks),
                         ["Из окна A", "Из окна B"])
        self.assertEqual(len({t.task_id for t in fresh.tasks}), 2)

    def test_stale_window_cannot_change_deleted_task(self):
        task = self.planner.add_task(make_task())
        self.other.reload_if_changed()
        self.planner.delete_task(task.task_id)
        with self.assertRaises(ValueError):
            self.other.update_task(task.task_id, make_task("Поздно"))
        self.assertEqual(self.new_planner().tasks, [])

    def test_reload_if_changed(self):
        self.other.reload_if_changed()
        self.planner.add_task(make_task())
        self.assertTrue(self.other.reload_if_changed())
        self.assertEqual(len(self.other.tasks), 1)
        self.assertFalse(self.other.reload_if_changed())

    def test_parallel_adds_keep_unique_ids(self):
        errors = []

        def worker(planner, label):
            try:
                for i in range(10):
                    planner.add_task(make_task(f"{label}{i}"))
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=worker, args=(self.planner, "A")),
                   threading.Thread(target=worker, args=(self.other, "B"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        tasks = self.new_planner().tasks
        self.assertEqual(len(tasks), 20)
        self.assertEqual(len({t.task_id for t in tasks}), 20)

    def test_busy_lock_gives_error_not_overwrite(self):
        self.planner.storage.lock_timeout = 0.2
        self.planner.storage.lock_path.write_text("busy")
        with self.assertRaises(StorageError):
            self.planner.add_task(make_task())
        self.assertEqual(self.new_planner().tasks, [])

    def test_stale_lock_is_removed(self):
        lock = self.planner.storage.lock_path
        lock.write_text("old")
        old = time.time() - 120
        os.utime(lock, (old, old))
        self.planner.add_task(make_task())
        self.assertEqual(len(self.new_planner().tasks), 1)


class BackupRecoveryTests(PlannerTestCase):
    def broken_copies(self):
        return list(Path(self.temp_dir.name).glob("data.json*broken-*"))

    def test_main_and_first_backup_corrupted(self):
        for title in ("Первое", "Второе", "Третье"):
            self.planner.add_task(make_task(title))
        # .bak2 хранит состояние двух последних сохранений назад: одно задание
        self.file_path.write_text("{ сломан", encoding="utf-8")
        self.planner.storage.backup_path.write_text("тоже сломан", encoding="utf-8")
        planner = self.new_planner()
        self.assertIn("резервной копии 2", planner.load_warning)
        self.assertEqual(len(planner.subjects), 2)
        self.assertEqual([t.title for t in planner.tasks], ["Первое"])
        self.assertEqual(len(self.broken_copies()), 2)
        self.assertEqual(self.new_planner().load_warning, "")  # файл исправлен

    def test_all_three_files_corrupted(self):
        self.planner.add_task(make_task())
        self.planner.add_task(make_task("Ещё"))
        for path in (self.file_path, self.planner.storage.backup_path,
                     self.planner.storage.backup2_path):
            path.write_text("не JSON", encoding="utf-8")
        planner = self.new_planner()
        self.assertEqual((planner.subjects, planner.tasks), ([], []))
        self.assertIn("пустой список", planner.load_warning)
        self.assertEqual(len(self.broken_copies()), 3)
        planner.add_subject("Python")  # программа продолжает работать
        self.assertEqual(self.new_planner().subject_names(), ["Python"])


class SubjectRenameTrashSettingsTests(PlannerTestCase):
    def test_rename_subject_updates_tasks(self):
        task = self.planner.add_task(make_task())
        self.planner.rename_subject("Python", "Программирование")
        self.assertIn("Программирование", self.planner.subject_names())
        self.assertEqual(self.planner.get_task(task.task_id).subject,
                         "Программирование")
        self.assertEqual(self.new_planner().tasks[0].subject, "Программирование")

    def test_rename_subject_errors(self):
        with self.assertRaises(ValueError):
            self.planner.rename_subject("Python", "математика")
        with self.assertRaises(ValueError):
            self.planner.rename_subject("Python", " ")
        with self.assertRaises(ValueError):
            self.planner.rename_subject("Нет такого", "Новый")
        self.planner.rename_subject("Python", "PYTHON")  # смена регистра

    def test_delete_goes_to_trash_and_restores(self):
        task = self.planner.add_task(make_task("Удаляемое"))
        self.planner.delete_task(task.task_id)
        self.assertEqual(self.planner.tasks, [])
        self.assertEqual(len(self.new_planner().trash), 1)
        restored = self.planner.restore_task(task.task_id)
        self.assertEqual(restored.title, "Удаляемое")
        self.assertEqual(len(self.planner.tasks), 1)
        self.assertEqual(self.planner.trash, [])

    def test_ids_are_not_reused_after_delete(self):
        first = self.planner.add_task(make_task("Первое"))
        self.planner.delete_task(first.task_id)
        second = self.planner.add_task(make_task("Второе"))
        self.assertNotEqual(first.task_id, second.task_id)

    def test_restore_needs_existing_subject(self):
        task = self.planner.add_task(make_task(subject="Математика"))
        self.planner.delete_task(task.task_id)
        self.planner.delete_subject("Математика")
        with self.assertRaises(ValueError):
            self.planner.restore_task(task.task_id)
        with self.assertRaises(ValueError):
            self.planner.restore_task(999)

    def test_purge_trash(self):
        task = self.planner.add_task(make_task())
        self.planner.delete_task(task.task_id)
        self.planner.purge_trash()
        self.assertEqual(self.new_planner().trash, [])

    def test_daily_limit_setting(self):
        self.assertEqual(self.planner.daily_limit, 6.0)
        self.planner.set_daily_limit(4.5)
        self.assertEqual(self.new_planner().daily_limit, 4.5)
        for bad in (0, 25, float("nan"), "5"):
            with self.subTest(limit=bad):
                with self.assertRaises(ValueError):
                    self.planner.set_daily_limit(bad)
        self.assertEqual(self.planner.daily_limit, 4.5)

    def test_subject_statistics(self):
        self.planner.add_task(make_task(hours=3, actual_hours=1))
        self.planner.add_task(make_task(hours=2, completed=True))
        row = self.planner.subject_statistics()[0]
        self.assertEqual((row["subject"], row["total"], row["percent"]),
                         ("Python", 2, 50))
        self.assertEqual(row["remaining_hours"], 2)

    def test_export_csv(self):
        self.planner.add_task(make_task("Экспорт; с точкой с запятой"))
        path = Path(self.temp_dir.name) / "out.csv"
        self.planner.export_csv(path)
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        with open(path, encoding="utf-8-sig", newline="") as file:
            rows = list(csv.reader(file, delimiter=";"))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], "Экспорт; с точкой с запятой")

    def test_export_csv_error(self):
        with self.assertRaises(StorageError):
            self.planner.export_csv(Path(self.temp_dir.name) / "нет" / "out.csv")


if __name__ == "__main__":
    unittest.main()
