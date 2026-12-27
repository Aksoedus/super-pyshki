/* Local visual prototype: no API, tracking, persistence or payment calls. */
const MAX_PER_FLAVOR = 100;
const MAX_TOTAL = 200;
const rows = [...document.querySelectorAll('[data-offer]')];
const totalOutput = document.querySelector('#order-total');
const quantityCaption = document.querySelector('#quantity-caption');
const cartStatus = document.querySelector('#cart-status');
const headerCount = document.querySelector('#header-count');
const clearButton = document.querySelector('#clear-cart');
const money = new Intl.NumberFormat('ru-RU', {
  style: 'currency', currency: 'RUB', maximumFractionDigits: 0,
});

function quantityOf(row) {
  const value = Number(row.querySelector('input').value);
  return Number.isSafeInteger(value) && value >= 0 ? Math.min(MAX_PER_FLAVOR, value) : 0;
}

function countWord(count) {
  const lastTwo = count % 100;
  if (lastTwo >= 11 && lastTwo <= 14) return 'пышек';
  if (count % 10 === 1) return 'пышка';
  if ([2, 3, 4].includes(count % 10)) return 'пышки';
  return 'пышек';
}

function renderCart(message) {
  let quantity = 0;
  let totalMinor = 0;
  rows.forEach((row) => {
    const count = quantityOf(row);
    quantity += count;
    totalMinor += count * Number(row.dataset.priceMinor);
    row.querySelector('[data-step="-1"]').disabled = count === 0;
  });
  rows.forEach((row) => {
    row.querySelector('[data-step="1"]').disabled = row.querySelector('input').disabled || quantity >= MAX_TOTAL || quantityOf(row) >= MAX_PER_FLAVOR;
  });
  totalOutput.textContent = money.format(totalMinor / 100);
  headerCount.textContent = String(quantity);
  headerCount.setAttribute('aria-label', `В корзине ${quantity} ${countWord(quantity)}`);
  quantityCaption.textContent = quantity ? `${quantity} ${countWord(quantity)} в коробочке` : 'Пока ни одной пышки';
  clearButton.disabled = quantity === 0;
  cartStatus.textContent = message || (quantity ? 'Стоимость выбранных пышек.' : 'Добавь пышки с помощью кнопок «+».');
}

rows.forEach((row) => {
  const input = row.querySelector('input');
  const normalize = () => {
    const otherCount = rows.reduce((sum, other) => sum + (other === row ? 0 : quantityOf(other)), 0);
    const raw = Number(input.value);
    const next = Number.isFinite(raw) ? Math.max(0, Math.min(MAX_PER_FLAVOR, MAX_TOTAL - otherCount, Math.trunc(raw))) : 0;
    input.value = String(next);
    renderCart(raw !== next ? 'До 100 пышек одного вида и до 200 в коробочке.' : undefined);
  };
  input.addEventListener('input', normalize);
  input.addEventListener('change', normalize);
  row.querySelectorAll('[data-step]').forEach((button) => {
    button.addEventListener('click', () => {
      input.value = String(quantityOf(row) + Number(button.dataset.step));
      normalize();
    });
  });
});

export function resetCart() {
  rows.forEach((row) => { row.querySelector('input').value = '0'; });
  renderCart('Коробочка пуста. Можно собрать новую.');
}

clearButton.addEventListener('click', resetCart);

document.querySelector('#order-choices').disabled = false;
renderCart();

const contactForm = document.querySelector('#contact-form');
const nameInput = document.querySelector('#contact-name');
const messageInput = document.querySelector('#contact-message');
document.querySelector('#contact-fields').disabled = document.body.dataset.live === 'true';
nameInput.addEventListener('input', () => nameInput.setCustomValidity(''));
messageInput.addEventListener('input', () => messageInput.setCustomValidity(''));
contactForm.addEventListener('submit', (event) => {
  if (document.body.dataset.live === 'true') return;
  event.preventDefault();
  nameInput.setCustomValidity(nameInput.value.trim() ? '' : 'Укажи имя.');
  messageInput.setCustomValidity(messageInput.value.trim().length >= 10 ? '' : 'Напиши сообщение хотя бы из 10 символов.');
  if (!contactForm.reportValidity()) return;
  document.querySelector('#contact-status').textContent = 'Отправка сейчас недоступна. Попробуй позже.';
});

if (document.body.dataset.live === 'true') import('./live-shop.js');
