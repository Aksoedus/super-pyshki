import { api, context } from './api.js';

import { resetCart } from './site.js';

const confirmation = document.querySelector('#order-confirmation');
const choices = document.querySelector('#order-choices');
const clear = document.querySelector('#clear-cart');
const rows = [...document.querySelectorAll('[data-offer]')];
const status = document.querySelector('#cart-status');
const checkout = document.querySelector('#checkout');
const contactForm = document.querySelector('#contact-form');
const contactStatus = document.querySelector('#contact-status');
let prices = new Map();
let revision = 0;
let quotedRevision = -1;
let timer;
let orderKey = null;
let paymentEnabled = false;
let currentOrder = null;
let assortmentLoading = false;
const originalDescriptions = new Map(rows.map(row => [row.dataset.offer, row.querySelector('.offer-copy p').textContent]));

async function refreshAssortment() {
  if (assortmentLoading) return;
  assortmentLoading = true;
  try {
    const assortment = await api('/api/v1/assortment');
    const list = document.querySelector('.flavor-list');
    for (const item of assortment.items) {
      const row = rows.find(row => row.dataset.offer === item.code);
      const flavor = [...list.children].find(node => node.dataset.flavor === item.code);
      if (!row || !flavor) continue;
      const description = item.description || originalDescriptions.get(item.code);
      flavor.querySelector('p').textContent = description;
      row.querySelector('.offer-copy p').textContent = description;
      list.append(flavor);
    }
  } finally { assortmentLoading = false; }
}
const payButton = document.createElement('button');
payButton.type = 'button';
payButton.className = 'button button-primary';
payButton.textContent = 'Перейти к тестовой оплате';
payButton.hidden = true;
const orderActions = document.createElement('div');
orderActions.className = 'order-actions';
confirmation.after(orderActions);
orderActions.append(payButton);
const cancelButton = document.createElement('button');
cancelButton.type = 'button';
cancelButton.className = 'button button-secondary';
cancelButton.textContent = 'Отменить заказ и собрать новый';
cancelButton.hidden = true;
orderActions.append(cancelButton);

cancelButton.addEventListener('click', async () => {
  const identifier = currentOrder;
  if (!identifier) return;
  cancelButton.disabled = payButton.disabled = true;
  try {
    await api('/api/v1/orders/' + encodeURIComponent(identifier) + '/cancel', { method: 'POST' });
    if (currentOrder !== identifier) return;
    currentOrder = null;
    payButton.hidden = cancelButton.hidden = true;
    const url = new URL(location.href);
    url.searchParams.delete('order');
    history.replaceState(null, '', url);
    confirmation.textContent = 'Заказ отменён. Можно собрать новую коробочку.';
  } catch (error) {
    if (currentOrder === identifier) confirmation.textContent = error.message;
  } finally { cancelButton.disabled = payButton.disabled = false; }
});

async function showPaymentStatus() {
  if (!currentOrder) return;
  const identifier = currentOrder;
  const order = await api('/api/v1/orders/' + encodeURIComponent(identifier));
  if (currentOrder !== identifier) return;
  if (order.status === 'cancelled') {
    confirmation.textContent = order.payment_status === 'succeeded' ? 'Заказ отменён, но ЮKassa подтвердила оплату. Свяжитесь с владельцем.' : 'Заказ отменён. Можно собрать новую коробочку.';
    payButton.hidden = cancelButton.hidden = true;
    return;
  }
  cancelButton.hidden = order.status !== 'new' || order.payment_status === 'succeeded';
  const captions = { pending: 'Ожидает оплаты', succeeded: 'Оплата подтверждена', canceled: 'Платёж отменён', not_configured: 'Заказ оформлен' };
  confirmation.textContent = captions[order.payment_status] || 'Заказ оформлен';
  payButton.hidden = !paymentEnabled || ['succeeded', 'canceled'].includes(order.payment_status);
}

payButton.addEventListener('click', async () => {
  payButton.disabled = true;
  try {
    const result = await api('/api/v1/orders/' + encodeURIComponent(currentOrder) + '/payment', { method: 'POST' });
    if (result.confirmation_url) location.assign(result.confirmation_url);
    else await showPaymentStatus();
  } catch (error) {
    confirmation.textContent = error.message + ' Заказ сохранён, можно повторить оплату.';
  } finally { payButton.disabled = false; }
});

function selected() {
  return rows.filter(row => Number(row.querySelector('input').value) > 0).map(row => ({ code: row.dataset.offer, quantity: Number(row.querySelector('input').value), version: prices.get(row.dataset.offer)?.version || 0 }));
}

async function refreshPricing() {
  const data = await api('/api/v1/pricing');
  prices = new Map(data.offers.map(offer => [offer.code, offer]));
  for (const row of rows) {
    const offer = prices.get(row.dataset.offer);
    if (offer) { row.dataset.priceMinor = String(offer.price_minor); row.querySelector('.unit-price').textContent = `${(offer.price_minor / 100).toLocaleString('ru-RU')} ₽`; }
    else { row.querySelector('input').value = '0'; row.querySelectorAll('input,button').forEach(node => { node.disabled = true; }); }
  }
}

async function quote() {
  const current = revision;
  checkout.disabled = true;
  status.textContent = 'Проверяем стоимость на сервере…';
  try {
    const lines = selected();
    const result = await api('/api/v1/quote', { method: 'POST', body: { items: lines } });
    if (current !== revision) return;
    quotedRevision = current;
    document.querySelector('#order-total').textContent = `${(result.amount_minor / 100).toLocaleString('ru-RU')} ₽`;
    status.textContent = lines.length ? 'Стоимость проверена на сервере.' : 'Добавь пышки в коробочку.';
    checkout.disabled = !lines.length;
  } catch (error) {
    if (current !== revision) return;
    status.textContent = error.message;
    if (error.code === 'PRICE_CHANGED' || error.code === 'OFFER_UNAVAILABLE') await refreshPricing().catch(() => {});
  }
}

function scheduleQuote() {
  confirmation.textContent = '';
  revision += 1; orderKey = null; quotedRevision = -1; checkout.disabled = true;
  clearTimeout(timer); timer = setTimeout(quote, 250);
}

try {
  await context(); await refreshPricing();
  paymentEnabled = (await api('/api/v1/payment-config')).enabled;
  await refreshAssortment().catch(() => {});
  const returningOrder = new URL(location.href).searchParams.get('order');
  if (returningOrder && /^[a-f0-9-]{36}$/.test(returningOrder)) {
    currentOrder = returningOrder;
    await showPaymentStatus();
  }
  const site = await api('/api/v1/site');
  for (const [key, id] of [['address', 'live-address'], ['email', 'live-email'], ['hours', 'live-hours']]) {
    const node = document.getElementById(id); if (node && site[key]) node.textContent = site[key].value;
  }
  const stat = document.querySelector('#live-stat');
  if (Number(site.demo_stat?.value) > 0) {
    stat.textContent = `Коробочек собрано: ${site.demo_stat.value}`;
    stat.hidden = false;
  }
  document.querySelector('#order-contact').hidden = false;
  for (const row of rows) {
    row.querySelector('input').addEventListener('input', scheduleQuote);
    row.querySelectorAll('button').forEach(button => button.addEventListener('click', scheduleQuote));
  }
  document.querySelector('#clear-cart').addEventListener('click', scheduleQuote);
  await quote();
  document.querySelector('#contact-fields').disabled = false;
} catch (error) {
  status.textContent = error.message; checkout.disabled = true;
  document.querySelector('#contact-fields').disabled = true;
  contactStatus.textContent = 'Не удалось подключиться к серверу. Отправка недоступна.';
}

checkout.addEventListener('click', async () => {
  const name = document.querySelector('#order-name'); const email = document.querySelector('#order-email');
  if (!name.reportValidity() || !email.reportValidity() || quotedRevision !== revision || !selected().length) return;
  checkout.disabled = true;
  choices.disabled = true;
  clear.disabled = true;
  name.readOnly = email.readOnly = true;
  status.textContent = 'Оформляем заказ…';
  orderKey ||= crypto.randomUUID();
  try {
    const savedOrder = await api('/api/v1/orders', { method: 'POST', headers: { 'Idempotency-Key': orderKey }, body: { name: name.value, email: email.value, items: selected() } });
    revision += 1;
    quotedRevision = -1;
    orderKey = null;
    resetCart();
    name.value = email.value = '';
    status.textContent = '';
    confirmation.textContent = 'Заказ оформлен';
    currentOrder = savedOrder.id;
    payButton.hidden = !paymentEnabled;
    cancelButton.hidden = false;
    const url = new URL(location.href);
    url.searchParams.set('order', currentOrder);
    history.replaceState(null, '', url);
  } catch (error) { status.textContent = error.message; }
  finally {
    choices.disabled = false;
    name.readOnly = email.readOnly = false;
    clear.disabled = !selected().length;
    checkout.disabled = quotedRevision !== revision || !selected().length;
  }
});

contactForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!contactForm.reportValidity()) return;
  const button = document.querySelector('.contact-submit'); button.disabled = true;
  contactStatus.textContent = 'Отправляем пожелание…';
  try {
    await api('/api/v1/leads', { method: 'POST', body: { name: document.querySelector('#contact-name').value, email: document.querySelector('#contact-email').value, message: document.querySelector('#contact-message').value } });
    contactStatus.textContent = 'Спасибо! Пожелание получено.';
    contactForm.reset();
  } catch (error) { contactStatus.textContent = error.message; }
  finally { button.disabled = false; }
});

setInterval(() => {
  if (currentOrder && !document.hidden) showPaymentStatus().catch(() => {});
}, 15000);

setInterval(() => {
  if (!document.hidden) refreshAssortment().catch(() => {});
}, 30000);
