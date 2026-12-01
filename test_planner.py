"""Автоматизированные тесты логики планировщика (unittest)."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from planner.models import StudyTask
from planner.service import StudyPlanner
from planner.storage import JsonStorage, StorageError

TODAY = date(2026, 11, 30)  # понедельник


def make_task(title="Тестовое задание", subject="Python",
              due_date="2026-12-20", priority="Средний", hours=1.0,
              description="Описание теста", completed=False):
    return StudyTask(
        task_id=0, title=title, subject=subject, description=description,
        due_date=due_date, priority=priority, estimated_hours=hours,
        completed=completed,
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


if __name__ == "__main__":
    unittest.main()
