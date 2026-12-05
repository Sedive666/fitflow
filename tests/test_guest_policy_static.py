"""Независимые от PostgreSQL/Flask проверки матрицы прав на программы.

Это unit-проверки выделенной политики, а не HTTP-интеграционные тесты.
Для проверки HTTP и SQL запустите test_routes_mocked.py и
 test_new_courses_access.py в окружении с Flask и PostgreSQL.
"""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUEST_CODES = frozenset({'FREE-START', 'MOVE-BETTER', 'GYM-POWER'})


def get_policy_function():
    tree = ast.parse((ROOT / 'app.py').read_text(encoding='utf-8'))
    create = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'create_app')
    function = next(n for n in create.body if isinstance(n, ast.FunctionDef) and n.name == 'can_view_program')
    namespace = {'g': SimpleNamespace(user=None), 'GUEST_VISIBLE_COURSE_CODES': GUEST_CODES}
    exec(compile(ast.Module(body=[function], type_ignores=[]), '<access_policy>', 'exec'), namespace)
    return namespace, namespace['can_view_program']


class SubscriptionCheck:
    def __init__(self):
        self.user_id = None

    def execute(self, query, params):
        assert 'FROM active_subscriptions' in query
        self.user_id = params[0]
        return self

    def fetchone(self):
        return {'allowed': self.user_id == 2}


class GuestPolicyTests(unittest.TestCase):
    def test_guest_original_free_open_and_paid_locked(self):
        ns, can = get_policy_function()
        connection = SubscriptionCheck()
        for code in ('FREE-START', 'MOVE-BETTER'):
            self.assertTrue(can(connection, {'course_code': code, 'access_level': 'free'}))
        for code in ('GYM-POWER', 'GYM-BACK', 'GYM-PROGRESS'):
            self.assertFalse(can(connection, {'course_code': code, 'access_level': 'premium'}))
        for code in ('FREE-ENERGY', 'FREE-CORE', 'FREE-LEGS'):
            self.assertFalse(can(connection, {'course_code': code, 'access_level': 'free'}))

    def test_signed_in_without_subscription_and_subscriber(self):
        ns, can = get_policy_function()
        connection = SubscriptionCheck()
        for user_id in (1, 2):
            ns['g'].user = {'user_id': user_id}
            for code in ('FREE-START', 'MOVE-BETTER', 'FREE-ENERGY', 'FREE-CORE', 'FREE-LEGS'):
                self.assertTrue(can(connection, {'course_code': code, 'access_level': 'free'}))
            for code in ('GYM-POWER', 'GYM-BACK', 'GYM-PROGRESS'):
                self.assertEqual(can(connection, {'course_code': code, 'access_level': 'premium'}), user_id == 2)

    def test_catalog_filters_by_original_codes_and_guest_direct_links(self):
        source = (ROOT / 'app.py').read_text(encoding='utf-8')
        self.assertIn('AND (%s OR c.course_code = ANY(%s))', source)
        self.assertIn('(g.user is not None, list(GUEST_VISIBLE_COURSE_CODES),', source)
        self.assertIn("if not g.user and current['course_code'] not in GUEST_VISIBLE_COURSE_CODES:", source)


if __name__ == '__main__':
    unittest.main()
