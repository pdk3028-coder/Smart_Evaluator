"""Read the two HR exports by their headings, independently of column order."""
from collections import Counter
import re

import pandas as pd


# Both exports also contain unrelated personal information. Only map these fields.
LAYOUTS = {
    'current': ('소속', '실', '팀', '휴대전화'),
    'legacy': ('부서', '실명', '팀명', '핸드폰'),
}


def _text(value):
    return '' if pd.isna(value) else str(value).strip()


def _columns(header):
    labels = [''.join(_text(cell).split()) for cell in header]
    counts = Counter(labels)
    matches = [key for key, columns in LAYOUTS.items() if all(counts[col] for col in columns[:3])]
    if len(matches) != 1:
        raise ValueError('첫 행에서 명부 양식을 구분할 수 없습니다. 소속·실·팀 또는 부서·실명·팀명 열을 확인해 주세요.')
    layout = matches[0]
    required = ('사번', '성명', '직급', *LAYOUTS[layout][:3])
    optional = [LAYOUTS[layout][3]]
    if layout == 'current':
        optional.append('재직상태')
    indices = {}
    for label in (*required, *optional):
        if counts[label] > 1:
            raise ValueError(f'첫 행에 ‘{label}’ 열이 중복되어 있습니다. 열 이름을 확인해 주세요.')
        if counts[label]:
            indices[label] = labels.index(label)
        elif label in required:
            raise ValueError(f'첫 행에 필수 항목인 ‘{label}’ 열이 없습니다.')
    return layout, indices


def read_roster(filepath):
    """Return (layout, employees) without changing the database."""
    # Read headings as data so repeated names cannot be silently renamed by pandas.
    with pd.ExcelFile(filepath) as book:
        header = book.parse(header=None, nrows=1, dtype=str, keep_default_na=False)
        if header.empty:
            raise ValueError('첫 시트에 사원명부가 없습니다.')
        layout, columns = _columns(header.iloc[0])
        # Retain only the columns required for the import, in worksheet order.
        labels = sorted(columns, key=columns.get)
        table = book.parse(header=None, usecols=sorted(columns.values()), dtype=str, keep_default_na=False)
    table.columns = labels
    dept_col, office_col, team_col, phone_col = LAYOUTS[layout]
    records, seen = [], {}
    dept = office = team = ''
    for number, values in enumerate(table.iloc[1:].itertuples(index=False, name=None), start=2):
        row = dict(zip(labels, map(_text, values)))
        if not any(row.values()):
            continue
        current_dept, current_office, current_team = row[dept_col], row[office_col], row[team_col]
        if layout == 'current' or current_dept:
            # The new export contains complete rows. A blank team never inherits
            # another employee's team. In the old export a new parent resets its children.
            dept, office, team = current_dept, current_office, current_team
        elif current_office:
            office, team = current_office, current_team
        elif current_team:
            team = current_team

        emp_id, name = row['사번'], row['성명']
        if layout == 'legacy' and not emp_id and not name and not (row['직급'] or row.get(phone_col)):
            # An organization heading may precede its employees in the merged export.
            continue
        if not emp_id or not name:
            raise ValueError(f'{number}행의 사번과 성명을 모두 입력해 주세요.')
        if emp_id.upper() == 'ADMIN':
            raise ValueError(f'{number}행의 사번은 관리자용으로 예약되어 있습니다.')
        if layout == 'current' and not re.fullmatch(r'[0-9]{7}', emp_id):
            raise ValueError(f'{number}행의 사번이 7자리 숫자가 아닙니다. 앞자리 0이 사라졌는지 확인해 주세요.')
        if '재직상태' in row and row['재직상태'] not in ('재직', '휴직'):
            raise ValueError(f'{number}행의 재직상태를 확인해 주세요. 새 양식은 재직·휴직 사원을 지원합니다.')
        if emp_id in seen:
            raise ValueError(f'{seen[emp_id]}행과 {number}행의 사번이 중복됩니다. 중복 행을 정리해 주세요.')
        seen[emp_id] = number
        records.append({'emp_id': emp_id, 'name': name, 'team_name': team or office or dept,
                        'position': row['직급'], 'phone': row.get(phone_col, '')})
    if not records:
        raise ValueError('등록할 사원이 없습니다. 명부의 사번·성명 열을 확인해 주세요.')
    return layout, records
