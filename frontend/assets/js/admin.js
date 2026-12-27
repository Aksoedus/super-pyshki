import { api, context } from './api.js';
import { authenticate, registerPasskey } from './passkey.js';

const view = document.querySelector('#admin-view');
const status = document.querySelector('#admin-status');
const pagination = document.querySelector('#pagination');
let section = 'overview';
let offset = 0;
const PAGE_SIZE = 30;
const titles = { automation: 'Управление', payment_attempts: 'Попытки оплаты', overview: 'Обзор', users: 'Посетители', leads: 'Обращения', orders: 'Заказы', payments: 'Платежи', pricing: 'Цены', settings: 'Сайт и виджеты', audit: 'Журнал действий', passkeys: 'Passkey', sessions: 'Сессии', backups: 'Резервные копии' };
const rubles = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', minimumFractionDigits: 2 });
const columns = {
  payment_attempts: { order_id: 'Заказ', provider_id: 'Платёж ЮKassa', status: 'Статус', created_at: 'Создан', checked_at: 'Последняя проверка' },
  users: { name: 'Имя', email: 'Email (не подтверждён)', created_at: 'Создан' },
  leads: { id: 'ID', name: 'Имя', email: 'Email', message: 'Сообщение', status: 'Статус', created_at: 'Дата' },
  orders: { id: 'Заказ', amount_minor: 'Сумма', currency: 'Валюта', status: 'Статус заказа', payment_status: 'Оплата', created_at: 'Дата' },
  payments: { order_id: 'Заказ', provider: 'Провайдер', status: 'Статус', amount_minor: 'Сумма', currency: 'Валюта', created_at: 'Дата' },
  pricing: { code: 'Код', name: 'Название', price_minor: 'Цена, коп.', active: 'Доступен', version: 'Версия' },
  settings: { key: 'Поле', value: 'Значение', version: 'Версия' },
  audit: { event: 'Действие', target: 'Объект', created_at: 'Дата' },
  passkeys: { label: 'Название', device_type: 'Тип по WebAuthn', backed_up: 'Backup state', created_at: 'Добавлен', last_used_at: 'Последний вход' },
  sessions: { id: 'ID сессии', created_at: 'Создана', last_seen_at: 'Активность', expires_at: 'Истекает' },
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function button(label, handler) {
  const node = element('button', label, 'button button-secondary');
  node.type = 'button';
  node.addEventListener('click', async () => {
    node.disabled = true;
    status.textContent = 'Ожидаем подтверждение…';
    try { await handler(); } catch (error) { failure(error); }
    finally { node.disabled = false; }
  });
  return node;
}

function failure(error) {
  status.textContent = error.name === 'NotAllowedError' ? 'Подтверждение отменено.' : error.message;
  if (error.status === 401) location.assign('/admin/login');
}

async function confirmedWrite(path, method, body) {
  await authenticate(true);
  await api(path, { method, body });
  await load();
  status.textContent = 'Изменение сохранено и записано в журнал.';
}

function actions(row, cell) {
  if (section === 'pricing') {
    const input = element('input'); input.type = 'number'; input.min = '1'; input.max = '1000000'; input.value = row.price_minor;
    input.setAttribute('aria-label', `Цена в копейках: ${row.name}`);
    const active = element('input'); active.type = 'checkbox'; active.checked = row.active; active.setAttribute('aria-label', `Доступность: ${row.name}`);
    cell.append(input, active, button('Сохранить', async () => {
      if (!input.reportValidity()) return;
      await confirmedWrite(`/api/v1/admin/pricing/${encodeURIComponent(row.code)}`, 'PATCH', { price_minor: Number(input.value), active: active.checked, version: row.version });
    }));
  } else if (section === 'settings') {
    const input = element('input'); input.value = row.value; input.maxLength = 500; input.setAttribute('aria-label', `Значение поля ${row.key}`);
    cell.append(input, button('Сохранить', () => confirmedWrite(`/api/v1/admin/settings/${encodeURIComponent(row.key)}`, 'PATCH', { value: input.value, version: row.version })));
  } else if (section === 'leads' || section === 'orders') {
    if (section === 'orders') cell.append(button('Состав заказа', async () => {
      const result = await api('/api/v1/admin/orders/' + encodeURIComponent(row.id) + '/details');
      const details = element('div');
      for (const item of result.items) details.append(element('p', item.name_snapshot + ' × ' + item.quantity + ' — ' + rubles.format(item.line_total_minor / 100)));
      cell.append(details);
    }));
    const choices = section === 'leads' ? ['new', 'in_progress', 'closed'] : ['new', 'confirmed', 'ready', 'completed', 'cancelled'];
    const select = element('select'); select.setAttribute('aria-label', `Статус ${row.id}`);
    for (const choice of choices) { const option = element('option', choice); option.value = choice; option.selected = choice === row.status; select.append(option); }
    cell.append(select, button('Изменить', () => confirmedWrite(`/api/v1/admin/${section}/${encodeURIComponent(row.id)}`, 'PATCH', { status: select.value })));
  } else if (section === 'passkeys' || section === 'sessions') {
    cell.append(button(section === 'passkeys' ? 'Отозвать ключ' : 'Завершить сессию', async () => {
      if (!window.confirm('Подтвердить отзыв? Для действия потребуется Passkey.')) return;
      await confirmedWrite(`/api/v1/admin/${section}/${encodeURIComponent(row.id)}`, 'DELETE');
    }));
  }
}

function table(rows) {
  if (!rows.length) { view.append(element('p', 'Пока нет записей.', 'admin-help')); return; }
  const wrapper = element('div', undefined, 'table-scroll');
  const node = element('table', undefined, 'admin-table');
  const head = element('thead'); const headRow = element('tr');
  for (const label of Object.values(columns[section])) { const cell = element('th', label); cell.scope = 'col'; headRow.append(cell); }
  const hasActions = ['pricing', 'settings', 'leads', 'orders', 'passkeys', 'sessions'].includes(section);
  if (hasActions) headRow.append(element('th', 'Действия'));
  head.append(headRow); node.append(head);
  const body = element('tbody');
  for (const row of rows) {
    const tr = element('tr');
    for (const key of Object.keys(columns[section])) {
      const raw = row[key];
      if (key === 'amount_minor' && Number.isSafeInteger(raw)) {
        tr.append(element('td', rubles.format(raw / 100)));
        continue;
      }
      const value = key.endsWith('_at') && raw ? new Date(raw * 1000).toLocaleString('ru-RU') : (typeof raw === 'boolean' ? (raw ? 'Да' : 'Нет') : (raw ?? '—'));
      tr.append(element('td', value));
    }
    if (hasActions) { const cell = element('td'); actions(row, cell); tr.append(cell); }
    body.append(tr);
  }
  node.append(body); wrapper.append(node); view.append(wrapper);
}

async function load() {
  status.textContent = 'Загрузка…'; view.replaceChildren(); pagination.hidden = true;
  document.querySelector('#section-title').textContent = titles[section];
  if (section === 'automation') {
    await automationView();
  } else if (section === 'overview') {
    const result = await api('/api/v1/admin/overview');
    const grid = element('div', undefined, 'overview-grid');
    for (const [key, label] of Object.entries({ users: 'Контактов посетителей', leads: 'Обращений', orders: 'Заказов', payments: 'Платёжных записей' })) {
      const card = element('div', undefined, 'overview-stat'); card.append(element('p', label), element('strong', result[key])); grid.append(card);
    }
    view.append(grid);
  } else if (section === 'passkeys') {
    view.append(element('p', 'Добавь резервный Passkey, например на iPhone. Браузер предложит доступные способы. Флаги WebAuthn не доказывают аппаратную защиту или отсутствие синхронизации.', 'admin-help'));
    const tools = element('div', undefined, 'admin-tools');
    const label = element('label', 'Название резервного ключа'); const input = element('input'); input.maxLength = 80; input.required = true; input.value = 'Резервный Passkey'; label.append(input);
    tools.append(label, button('Добавить Passkey', async () => { if (!input.reportValidity()) return; await authenticate(true); await registerPasskey({ label: input.value, backup: true }); await load(); status.textContent = 'Резервный Passkey добавлен.'; }));
    view.append(tools); table((await api('/api/v1/admin/passkeys')).items);
  } else if (section === 'sessions') {
    view.append(button('Завершить все сессии', async () => { if (!window.confirm('Будет завершена и эта сессия. Продолжить?')) return; await authenticate(true); await api('/api/v1/admin/sessions/revoke-all', { method: 'POST' }); location.assign('/admin/login'); }));
    const result = await api('/api/v1/admin/sessions'); view.append(element('p', `Текущая сессия: ${result.current_id}. Смена IP или VPN не завершает вход.`, 'admin-help')); table(result.items);
  } else if (section === 'backups') {
    view.append(element('p', 'Будет создана согласованная копия SQLite. Она содержит приватные данные: сохрани её в защищённое место вне Amvera. Восстановление выполняется только в режиме обслуживания по DEPLOY.md.', 'admin-help'));
    view.append(button('Создать и скачать копию', async () => {
      await authenticate(true); const result = await api('/api/v1/admin/backups', { method: 'POST' });
      const link = element('a', 'Скачать готовую копию', 'text-link'); link.href = `/api/v1/admin/backups/${encodeURIComponent(result.id)}`; link.download = 'mark1-backup.db'; view.append(link); link.click(); status.textContent = 'Согласованная резервная копия создана.';
    }));
  } else {
    const result = await api(`/api/v1/admin/records/${section}?offset=${offset}&limit=${PAGE_SIZE}`);
    table(result.items); pagination.hidden = result.total <= PAGE_SIZE;
    document.querySelector('#previous-page').disabled = offset === 0;
    document.querySelector('#next-page').disabled = offset + PAGE_SIZE >= result.total;
    document.querySelector('#page-caption').textContent = result.total ? `${offset + 1}–${offset + result.items.length} из ${result.total}` : 'Нет записей';
  }
  status.textContent = 'Данные загружены.';
}

document.querySelectorAll('[data-section]').forEach(node => node.addEventListener('click', async () => {
  section = node.dataset.section; offset = 0;
  document.querySelectorAll('[data-section]').forEach(other => other.removeAttribute('aria-current'));
  node.setAttribute('aria-current', 'page');
  try { await load(); } catch (error) { failure(error); }
}));
document.querySelector('#previous-page').addEventListener('click', async () => { offset = Math.max(0, offset - PAGE_SIZE); try { await load(); } catch (error) { failure(error); } });
document.querySelector('#next-page').addEventListener('click', async () => { offset += PAGE_SIZE; try { await load(); } catch (error) { failure(error); } });
document.querySelector('#logout').addEventListener('click', async () => { try { await api('/api/v1/auth/logout', { method: 'POST' }); location.replace('/admin/login'); } catch (error) { failure(error); } });
try { const state = await context(); if (!state.authenticated) location.replace('/admin/login'); else await load(); } catch (error) { failure(error); }

async function automationView() {
  const result = await api('/api/v1/admin/automation');
  const settings = result.settings;
  view.append(button('Проверить статус', () => load()),
    element('p', '«Проверить статус» обновляет журнал и время запусков. Чтобы изменить витрину, сохрани настройки и нажми кнопку обновления ниже. Новые подписи появятся и в корзине в течение 30 секунд.', 'admin-help'));
  const form = element('form', undefined, 'admin-tools');
  const controls = {};
  for (const [key, caption, type] of [
    ['enabled', 'Автоматизация включена', 'checkbox'],
    ['gigachat_enabled', 'Использовать GigaChat', 'checkbox'],
    ['interval_minutes', 'Интервал, минут', 'number'],
    ['daily_limit', 'Лимит запросов GigaChat в день', 'number'],
  ]) {
    const label = element('label', caption);
    const input = element('input');
    input.type = type;
    if (type === 'checkbox') input.checked = settings[key];
    else { input.value = settings[key]; input.min = key === 'daily_limit' ? '0' : '1'; input.max = key === 'daily_limit' ? '1000' : '1440'; input.required = true; }
    controls[key] = input;
    label.append(input); form.append(label);
  }
  form.addEventListener('submit', event => event.preventDefault());
  form.append(button('Сохранить', async () => {
    if (!form.reportValidity()) return;
    await confirmedWrite('/api/v1/admin/automation', 'PATCH', {
      version: settings.version, enabled: controls.enabled.checked, gigachat_enabled: controls.gigachat_enabled.checked,
      interval_minutes: Number(controls.interval_minutes.value), daily_limit: Number(controls.daily_limit.value),
    });
  }), button(settings.gigachat_enabled ? 'Обновить описания' : 'Изменить порядок вкусов', async () => {
    await authenticate(true);
    status.textContent = settings.gigachat_enabled ? 'Создаём новые описания…' : 'Меняем порядок вкусов…';
    const result = await api('/api/v1/admin/automation/run', { method: 'POST', body: { version: settings.version } });
    await load();
    status.textContent = result.ok ? (settings.gigachat_enabled ? 'Новые описания опубликованы.' : 'Порядок вкусов изменён. Описания останутся исходными, пока GigaChat выключен.') : 'Обновление не применено. ' + (result.error || result.run_status);
  }),
  button('Остановить автоматизацию', () => confirmedWrite('/api/v1/admin/automation/stop', 'POST', { version: settings.version })));
  const date = value => value ? new Date(value * 1000).toLocaleString('ru-RU') : '—';
  view.append(form, element('p', 'Последнее обновление: ' + date(settings.last_run_at) + '. Следующее: ' + (settings.enabled ? date(settings.next_run_at) : 'выключено'), 'admin-help'),
    element('p', settings.active_run ? 'Генерация выполняется' : 'Генерация не выполняется', 'admin-help'));
  view.append(element('h2', 'Расход токенов'));
  for (const day of result.usage) view.append(element('p', day.day + ': запросов ' + day.requests + ', токенов ' + day.tokens));
  view.append(element('h2', 'История обновлений'));
  for (const run of result.runs) view.append(element('p', date(run.created_at) + ' · ' + run.source + ' · ' + run.status + (run.error ? ' · ' + run.error : '') + ' · токенов ' + run.tokens));
}
