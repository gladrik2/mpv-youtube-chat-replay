# SPDX-License-Identifier: AGPL-3.0-only
import unittest
from twitch_replay import CommentsServiceError, ReplayError, parse_page


class CommentsErrorTests(unittest.TestCase):
    def test_exact_service_error_is_typed(self):
        result = {'errors': [{'message': 'service error', 'path': ['video', 'comments']}]}
        for body in (result, [result]):
            with self.assertRaises(CommentsServiceError):
                parse_page(body, 6135)

    def test_other_errors_not_typed_as_probable_eof(self):
        errors = [
            {'message': 'service error', 'path': ['video']},
            {'message': 'unauthorized', 'path': ['video', 'comments']},
            {'message': 'service error', 'path': ['video', 'comments'], 'extensions': {'code': 'RATE_LIMITED'}},
        ]
        cases = [{'errors': [e]} for e in errors]
        cases.append({'errors': [errors[0], {'message': 'service error', 'path': ['video', 'comments']}]})
        cases.append({'error': 'service error'})
        cases.append({'data': {'video': {'comments': None}}})
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ReplayError) as raised:
                    parse_page(case, 6135)
                self.assertNotIsInstance(raised.exception, CommentsServiceError)


if __name__ == '__main__':
    unittest.main()
