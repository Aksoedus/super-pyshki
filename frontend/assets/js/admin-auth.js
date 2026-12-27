import { context } from './api.js';
import { authenticate, registerPasskey, supported } from './passkey.js';

const form = document.querySelector('#auth-form');
const button = document.querySelector('#auth-submit');
const status = document.querySelector('#auth-status');
const setup = document.body.dataset.authPage === 'setup';
let available = false;

try {
  const state = await context();
  available = supported() && (!setup || state.setup_available);
  if (state.authenticated && !setup) location.replace('/admin');
  button.disabled = !available;
  status.textContent = !supported() ? 'Для Passkey нужен современный браузер и HTTPS.' : (setup && !state.setup_available ? 'Первоначальная регистрация закрыта или срок токена истёк. Обратись к настройкам проекта Amvera.' : 'Подтверди действие в системном окне своего аутентификатора.');
} catch (error) {
  status.textContent = error.message;
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!available || button.disabled) return;
  button.disabled = true;
  status.textContent = 'Ожидаем подтверждение Passkey. PIN вводится только в системном окне.';
  try {
    if (setup) {
      const token = document.querySelector('#setup-token');
      await registerPasskey({ token: token.value, label: document.querySelector('#key-label').value });
      token.value = '';
    } else await authenticate();
    location.replace('/admin');
  } catch (error) {
    status.textContent = error.name === 'NotAllowedError' ? 'Подтверждение отменено или истекло. Можно повторить.' : error.message;
    button.disabled = false;
  }
});
