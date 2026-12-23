"""Exercise both roster formats with synthetic workbooks and an isolated database."""
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
from routes import api_bp


CURRENT = ('사번', '성명', '소속', '실', '팀', '직급', '휴대전화', '재직상태')
LEGACY = ('사번', '성명', '부서', '실명', '팀명', '직급', '핸드폰')
ROW = ('0123456', '가상사원', '본부', '기획실', '기획팀', 'G4', '010-0000-0001', '재직')


def workbook(headers, *rows, merges=()):
    output = io.BytesIO()
    book = Workbook()
    sheet = book.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    for cells in merges:
        sheet.merge_cells(cells)
    book.save(output)
    book.close()
    return output.getvalue()


class RosterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db_path = patch.object(db, 'DB_PATH', str(Path(directory.name) / 'roster.db'))
        db_path.start()
        self.addCleanup(db_path.stop)
        db.init_db()
        app = Flask(__name__)
        app.testing = True
        app.register_blueprint(api_bp, url_prefix='/api')
        self.client = app.test_client()

    def upload(self, content, *, preview=False, **fields):
        return self.client.post(
            '/api/admin/upload-excel' + ('?preview=1' if preview else ''),
            data={'file': (io.BytesIO(content), 'roster.xlsx'), **fields},
            headers={'X-App-Version': '2'},
        )

    def preview(self, content):
        response = self.upload(content, preview=True)
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def apply(self, content, plan, **fields):
        response = self.upload(content, preview_token=plan['preview_token'], **fields)
        self.assertEqual(response.status_code, 200, response.json)

    def test_reordered_current_columns_preserve_ids_and_use_only_roster_fields(self):
        content = workbook(
            ('직위', '팀', '성명', '사내전화', '실', '사번', '직급', '소속', '휴대전화', '재직상태', '주민등록번호'),
            ('대리', '기획팀', '가상사원', '1234', '기획실', '0123456', 'G4', '본부', '010-0000-0001', '재직', 'sensitive-marker'),
            ('과장', None, '가상사원', '1235', '지원실', '0123457', 'G3', '본부', None, '휴직', None),
            ('차장', None, '예시사원', '1236', None, '0123458', 'G2', '연구소', None, '재직', None),
        )
        plan = self.preview(content)
        self.assertEqual(plan['layout'], 'current')
        self.assertEqual((plan['inserted'], plan['updated'], plan['skipped']), (3, 0, 0))
        self.assertNotIn('sensitive-marker', str(plan))
        self.assertEqual(db.get_all_employees(), [])
        self.apply(content, plan)
        first = db.get_employee_by_emp_id('0123456')
        self.assertEqual((first['team_name'], first['position'], first['phone']), ('기획팀', 'G4', ROW[6]))
        self.assertFalse(first['ssn'])
        self.assertEqual(db.get_employee_by_emp_id('0123457')['team_name'], '지원실')
        self.assertEqual(db.get_employee_by_emp_id('0123458')['team_name'], '연구소')
        self.assertEqual(self.preview(content)['skipped'], 3)

    def test_legacy_merged_organization_stops_at_new_department(self):
        content = workbook(
            LEGACY, ROW[:-1],
            ('0123457', '둘', None, None, None, 'G3', None),
            ('0123458', '셋', '연구소', None, None, 'G2', None),
            merges=('C2:C3', 'D2:D3', 'E2:E3'),
        )
        plan = self.preview(content)
        self.assertEqual(plan['layout'], 'legacy')
        self.apply(content, plan)
        self.assertEqual(db.get_employee_by_emp_id('0123456')['phone'], ROW[6])
        self.assertEqual(db.get_employee_by_emp_id('0123457')['team_name'], '기획팀')
        self.assertEqual(db.get_employee_by_emp_id('0123458')['team_name'], '연구소')

    def test_blanks_and_omitted_employees_are_preserved(self):
        self.assertTrue(db.insert_single_employee(ROW[0], ROW[1], ROW[4], ROW[5], ROW[6])[0])
        self.assertTrue(db.insert_single_employee('0123457', '명부누락')[0])
        before = db.get_all_employees()
        for headers in (CURRENT, CURRENT[:6], LEGACY[:6]):
            with self.subTest(headers=headers):
                content = workbook(headers, (ROW[0], ROW[1], None, None, None, None, None, '재직')[:len(headers)])
                plan = self.preview(content)
                self.assertEqual((plan['missing_count'], plan['skipped']), (1, 1))
                self.apply(content, plan)
                self.assertEqual(db.get_all_employees(), before)

    def test_name_change_requires_confirmation_and_keeps_the_employee_id(self):
        self.assertTrue(db.insert_single_employee(ROW[0], '이전이름')[0])
        original = db.get_employee_by_emp_id(ROW[0])
        content = workbook(CURRENT, ROW)
        plan = self.preview(content)
        self.assertEqual((plan['name_change_count'], plan['updated'], plan['inserted']), (1, 1, 0))
        self.assertEqual(plan['changes'][0]['before']['name'], original['name'])
        self.assertEqual(self.upload(content, preview_token=plan['preview_token']).status_code, 400)
        self.assertEqual(db.get_employee_by_emp_id(ROW[0]), original)
        self.apply(content, plan, confirm_name_changes='1')
        updated = db.get_employee_by_emp_id(ROW[0])
        self.assertEqual((updated['id'], updated['name']), (original['id'], ROW[1]))

    def test_invalid_files_cannot_apply_even_with_a_previous_preview(self):
        self.assertTrue(db.insert_single_employee('0123457', '기존사원')[0])
        before = db.get_all_employees()
        plan = self.preview(workbook(CURRENT, ROW))
        invalid = {
            'duplicate id': workbook(CURRENT, ROW, ROW),
            'duplicate header': workbook(CURRENT + ('사번',), ROW + ('0123458',)),
            'missing grade': workbook(CURRENT[:5] + ('직위',), ROW[:6]),
            'lost leading zero': workbook(CURRENT, (123456,) + ROW[1:]),
            'missing id': workbook(CURRENT, ROW, (None,) + ROW[1:]),
            'missing name': workbook(CURRENT, ROW, ('0123458', None) + ROW[2:]),
            'unexpected status': workbook(CURRENT, ROW[:-1] + ('퇴직',)),
        }
        for reason, content in invalid.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.upload(content, preview=True).status_code, 400)
                self.assertEqual(self.upload(content, preview_token=plan['preview_token']).status_code, 400)
                self.assertEqual(db.get_all_employees(), before)
                self.assertEqual(db.get_setting('last_upload_time'), '')
