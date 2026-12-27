let csrfToken = null;

export async function context() {
  const response = await fetch('/api/v1/auth/context', { credentials: 'same-origin', cache: 'no-store' });
  if (!response.ok) throw new Error('Не удалось открыть защищённую сессию. Обнови страницу.');
  const data = await response.json();
  csrfToken = data.csrf_token;
  return data;
}

const errors = {
  ORDER_CANNOT_CANCEL: 'Этот заказ уже оплачен или принят в работу. Для отмены свяжись с владельцем.',
  ORDER_CANCELLED: 'Заказ отменён. Оформи новый заказ.',
  PAYMENT_UNAVAILABLE: 'Платёжный сервис временно недоступен.',
  PAYMENT_IN_PROGRESS: 'Платёж создаётся. Попробуй через минуту.',
  PAYMENT_REVIEW_REQUIRED: 'Требуется сверка платежа владельцем.',
  AUTOMATION_BUSY_OR_LIMIT: 'Задача уже выполняется или исчерпан дневной лимит.',
  PAYMENT_NOT_CONFIGURED: 'Оплата временно недоступна.',
  AUTHENTICATION_REQUIRED: 'Требуется вход через Passkey.',
  REAUTHENTICATION_REQUIRED: 'Подтверди действие своим Passkey ещё раз.',
  INVALID_CREDENTIAL: 'Не удалось проверить Passkey. Попробуй начать вход заново.',
  INVALID_CHALLENGE: 'Подтверждение истекло или уже использовано. Начни заново.',
  SETUP_UNAVAILABLE: 'Первоначальная регистрация недоступна: проверь токен, срок действия или наличие владельца.',
  RATE_LIMITED: 'Слишком много попыток. Подожди перед повтором.',
  PRICE_CHANGED: 'Цена изменилась. Обнови страницу и проверь новый расчёт.',
  VERSION_CONFLICT: 'Данные уже изменились. Обнови раздел.',
  CSRF_REJECTED: 'Сессия обновилась. Перезагрузи страницу.',
  INVALID_INPUT: 'Проверь заполнение полей.',
  LAST_PASSKEY_REQUIRED: 'Нельзя удалить последний действующий Passkey.',
};

export async function api(path, { method = 'GET', body, headers = {} } = {}) {
  if (method !== 'GET' && !csrfToken) await context();
  const response = await fetch(path, {
    method, credentials: 'same-origin', cache: 'no-store',
    headers: { ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...(method !== 'GET' ? { 'X-CSRF-Token': csrfToken } : {}), ...headers },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data.code || data.detail?.code || 'REQUEST_FAILED';
    const error = new Error(errors[code] || 'Запрос не выполнен. Попробуй ещё раз.');
    error.code = code;
    error.status = response.status;
    throw error;
  }
  return data;
}
