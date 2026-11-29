import './Assistant.css';

export default function Assistant() {
  return (
    <div>
      <h1>AI-помощник</h1>

      <div className="chat-wrap">
        <div className="chat-messages">
          <div className="msg bot">AI-помощник пока не подключён: для него нужен отдельный серверный провайдер и ключ доступа. Внешние запросы из браузера не отправляются.</div>
        </div>
        <div className="chat-input">
          <input disabled value="Отправка недоступна" readOnly aria-label="Сообщение AI" />
          <button className="btn btn-primary" disabled>Отправить</button>
        </div>
      </div>
    </div>
  );
}
