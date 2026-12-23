import { useState } from 'react';
import { apiFetch } from '../api';
import './EmployeeRosterUpload.css';

const fields = [
  ['team_name', '소속'],
  ['position', '직급'],
  ['phone', '휴대전화'],
];

function hasNameChange({ before, employee }) {
  return before && before.name !== employee.name;
}

function ChangeRow({ change }) {
  const { employee, before } = change;
  return (
    <li>
      <strong>
        {hasNameChange(change) && <>{before.name} → </>}{employee.name}
      </strong>
      <span className="roster-id">{employee.emp_id}</span>
      {!before && <span className="roster-new">신규</span>}
      {fields.map(([key, label]) => {
        const oldValue = before?.[key] || '';
        const newValue = employee[key] || '';
        if (oldValue === newValue) return null;
        return (
          <div className="roster-field" key={key}>
            <span>{label}</span>
            <span>{before && <>{oldValue || '없음'} → </>}<b>{newValue || '없음'}</b></span>
          </div>
        );
      })}
    </li>
  );
}

function RosterPreview({ preview, confirmed, onConfirm, disabled }) {
  const { inserted, updated, skipped, missing_count: missing, changes } = preview;
  const renamed = changes.filter(hasNameChange);
  const others = changes.filter(change => change.changed && !hasNameChange(change));
  return (
    <>
      <section className="roster-summary" aria-label="명부 변경 요약" role="status">
        <strong>{preview.layout === 'current' ? '새 양식' : '기존 양식'} · 총 {(inserted + updated + skipped).toLocaleString('ko-KR')}명</strong>
        <div>신규 {inserted}명 · 수정 {updated}명 · 동일 {skipped}명</div>
        {missing > 0 && <p>파일에 없는 기존 사원 {missing}명은 그대로 유지됩니다.</p>}
      </section>
      {renamed.length > 0 && (
        <section className="roster-renamed" aria-label="성명 변경 확인">
          <strong>성명 변경 확인 · {renamed.length}명</strong>
          <p>사번은 같고 성명이 다릅니다. 개명 등으로 이름이 바뀐 경우에만 반영해 주세요. 제출한 평가는 당시 이름으로 보존됩니다.</p>
          <ul className="roster-changes">
            {renamed.map(change => <ChangeRow key={change.employee.emp_id} change={change} />)}
          </ul>
          <label>
            <input type="checkbox" checked={confirmed} disabled={disabled} required
              onChange={event => onConfirm(event.target.checked)} />
            각 사번의 변경 전후 이름이 같은 사람임을 확인했습니다.
          </label>
        </section>
      )}
      {others.length > 0 && (
        <ul className="roster-changes" aria-label="신규 사원 및 변경 항목" tabIndex={0}>
          {others.map(change => <ChangeRow key={change.employee.emp_id} change={change} />)}
        </ul>
      )}
    </>
  );
}

export default function EmployeeRosterUpload({ onApplied }) {
  const [preview, setPreview] = useState(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const needsConfirmation = preview?.name_change_count > 0;

  function clearPreview() {
    setPreview(null);
    setConfirmed(false);
    setMessage('');
    setError('');
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || (needsConfirmation && !confirmed)) return;
    const form = event.currentTarget;
    const body = new FormData(form);
    if (preview) body.append('preview_token', preview.preview_token);
    if (needsConfirmation && confirmed) body.append('confirm_name_changes', '1');
    setBusy(true);
    setError('');
    try {
      const response = await apiFetch(`/api/admin/upload-excel${preview ? '' : '?preview=1'}`, {
        method: 'POST', body,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || '명부를 처리하지 못했습니다.');
      if (!preview) {
        if (!data.preview_token || !['current', 'legacy'].includes(data.layout) ||
            data.changes.filter(hasNameChange).length !== data.name_change_count) {
          throw new Error('미리보기 정보를 확인할 수 없습니다. 화면을 새로고침해 주세요.');
        }
        setConfirmed(false);
        setPreview(data);
        return;
      }
      form.reset();
      clearPreview();
      setMessage(data.message);
      onApplied();
    } catch (err) {
      clearPreview();
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="roster-upload" onSubmit={submit}>
      <p>새 양식과 기존 양식을 자동으로 구분합니다. 새 양식은 재직자와 휴직자를 모두 포함합니다.</p>
      <input className="input-field" type="file" name="file" aria-label="사원명부 엑셀 파일"
        accept=".xls,.xlsx" required disabled={busy} onChange={clearPreview} />
      {message && <div className="alert alert-success" role="status">{message}</div>}
      {error && <div className="alert alert-error" role="alert">{error}</div>}
      {preview && <RosterPreview preview={preview} confirmed={confirmed} onConfirm={setConfirmed} disabled={busy} />}
      <p>소속은 팀 → 실 → 소속(기존 양식은 부서) 순으로 선택합니다. 소속·직급·휴대전화가 비어 있으면 기존 값을 유지합니다.</p>
      <button className={`btn ${preview ? 'btn-primary' : 'btn-secondary'}`} type="submit"
        disabled={busy || (needsConfirmation && !confirmed)}>
        {busy ? '처리 중...' : preview ? '확인한 변경사항 반영' : '명부 변경사항 미리보기'}
      </button>
    </form>
  );
}
