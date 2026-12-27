import { api, context } from './api.js';

function decode(value) {
  const text = value.replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(text + '='.repeat((4 - text.length % 4) % 4)), c => c.charCodeAt(0));
}

function encode(value) {
  return btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function serialize(credential) {
  if (typeof credential.toJSON === 'function') return credential.toJSON();
  const result = { id: credential.id, rawId: encode(credential.rawId), type: credential.type, response: { clientDataJSON: encode(credential.response.clientDataJSON) } };
  for (const key of ['attestationObject', 'authenticatorData', 'signature', 'userHandle']) {
    if (credential.response[key]) result.response[key] = encode(credential.response[key]);
  }
  if (credential.response.getTransports) result.response.transports = credential.response.getTransports();
  return result;
}

export function supported() {
  return window.isSecureContext && typeof PublicKeyCredential !== 'undefined' && Boolean(navigator.credentials);
}

export async function registerPasskey({ token, label, backup = false }) {
  if (!supported()) throw new Error('Для Passkey нужен поддерживаемый браузер и защищённый HTTPS-адрес.');
  const options = await api(backup ? '/api/v1/admin/passkeys/options' : '/api/v1/auth/setup/options', { method: 'POST', body: backup ? { label } : { token, label } });
  const publicKey = options.publicKey;
  publicKey.challenge = decode(publicKey.challenge);
  publicKey.user.id = decode(publicKey.user.id);
  for (const item of publicKey.excludeCredentials || []) item.id = decode(item.id);
  const credential = await navigator.credentials.create({ publicKey });
  if (!credential) throw new Error('Создание Passkey отменено.');
  await api('/api/v1/auth/registration/verify', { method: 'POST', body: { challenge_id: options.challenge_id, credential: serialize(credential) } });
  await context();
}

export async function authenticate(reauthenticate = false) {
  if (!supported()) throw new Error('Для Passkey нужен поддерживаемый браузер и защищённый HTTPS-адрес.');
  const options = await api('/api/v1/auth/options', { method: 'POST', body: { purpose: reauthenticate ? 'reauth' : 'login' } });
  const publicKey = options.publicKey;
  publicKey.challenge = decode(publicKey.challenge);
  for (const item of publicKey.allowCredentials || []) item.id = decode(item.id);
  const credential = await navigator.credentials.get({ publicKey });
  if (!credential) throw new Error('Подтверждение Passkey отменено.');
  await api('/api/v1/auth/verify', { method: 'POST', body: { challenge_id: options.challenge_id, credential: serialize(credential) } });
  await context();
}
