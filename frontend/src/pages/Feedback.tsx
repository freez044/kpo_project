import { useState, type FormEvent } from 'react';
import { ApiError, request } from '../api/client';
import './Feedback.css';

export default function Feedback() {
  const [subject, setSubject] = useState(''); const [message, setMessage] = useState(''); const [busy, setBusy] = useState(false); const [status, setStatus] = useState<string | null>(null);
  const handleSubmit = async (e: FormEvent) => { e.preventDefault(); setBusy(true); setStatus(null); try { await request('/feedback', { method: 'POST', body: { subject, message } }); setSubject(''); setMessage(''); setStatus('Обращение сохранено. Канал ответа не настроен, но сообщение доступно команде проекта.'); } catch (err) { setStatus(err instanceof ApiError ? err.message : 'Не удалось отправить обращение'); } finally { setBusy(false); } };

  return (
    <div>
      <h1>Помощь</h1>
      <p className="feedback-lead">Опишите проблему — обращение будет сохранено в защищённом локальном хранилище.</p>

      <form className="card feedback-form" onSubmit={handleSubmit}>
        <div className="field">
          <label htmlFor="feedback-subject">Тема обращения</label>
          <input id="feedback-subject" required minLength={3} maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="feedback-message">Описание проблемы</label>
          <textarea id="feedback-message" required minLength={10} maxLength={5000} rows={6} value={message} onChange={(e) => setMessage(e.target.value)}></textarea>
        </div>
        {status && <p className={status.startsWith('Обращение') ? 'form-success' : 'form-error'}>{status}</p>}
        <button disabled={busy} type="submit" className="btn btn-primary">{busy ? 'Отправляем…' : 'Отправить'}</button>
      </form>
    </div>
  );
}
