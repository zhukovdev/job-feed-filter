import unittest

from filter_posts import (
    extract_text,
    filter_messages,
    has_mandatory_c1,
    is_russian,
)


class FilterPostsTest(unittest.TestCase):
    def test_extract_text_preserves_links_without_mailto_duplication(self):
        node = [
            "Отклик: ",
            {"type": "text_link", "text": "форма", "href": "https://example.com/apply"},
            " или ",
            {"type": "email", "text": "hr@example.com", "href": "mailto:hr@example.com"},
        ]
        self.assertEqual(
            extract_text(node),
            "Отклик: форма (https://example.com/apply) или hr@example.com",
        )

    def test_is_russian_requires_sufficient_cyrillic_prose(self):
        self.assertTrue(
            is_russian(
                "Ищем Fullstack-разработчика на проект с TypeScript, Next.js и PostgreSQL."
            )
        )
        self.assertFalse(
            is_russian("Looking for a Senior Fullstack Engineer with React and Node.js.")
        )

    def test_mandatory_c1_distinguishes_optional_and_b2_c1_ranges(self):
        self.assertTrue(has_mandatory_c1("Требования: разговорный английский C1+."))
        self.assertFalse(has_mandatory_c1("Английский C1 будет плюсом."))
        self.assertFalse(has_mandatory_c1("Уровень английского B2-C1 для чтения документации."))

    def test_keeps_fullstack_post_even_when_non_profile_tech_mentioned_in_body(self):
        messages = [
            {
                "id": 10,
                "type": "message",
                "date": "2026-12-10T12:00:00",
                "text": (
                    "#вакансия #fullstack #typescript\n"
                    "Fullstack-разработчик (Next.js / Node.js)\n"
                    "Компания: ПродуктЛаб\n\n"
                    "Мы делаем веб-сервис бронирования и внутреннюю CRM.\n"
                    "В задачи входит интеграция с 1С и взаимодействие с командой QA."
                ),
            },
            {
                "id": 11,
                "type": "message",
                "date": "2026-12-11T12:00:00",
                "text": (
                    "#вакансия #golang\n"
                    "Senior Go Developer\n"
                    "Ищем опытного разработчика микросервисов на языке Go и Kubernetes."
                ),
            },
            {
                "id": 12,
                "type": "message",
                "date": "2026-12-12T12:00:00",
                "text": (
                    "#вакансия #frontend\n"
                    "Frontend Engineer (React)\n"
                    "Удалённая работа, не рассматриваем кандидатов из РФ."
                ),
            },
        ]

        kept, stats = filter_messages(messages, "2026-12-01")
        self.assertEqual([item["id"] for item in kept], [10])
        self.assertEqual(stats["non_profile_stack"], 1)
        self.assertEqual(stats["no_rf"], 1)

    def test_empty_messages_list_returns_zero_stats(self):
        kept, stats = filter_messages([], "2026-12-01")
        self.assertEqual(kept, [])
        self.assertEqual(stats["kept"], 0)


if __name__ == "__main__":
    unittest.main()
