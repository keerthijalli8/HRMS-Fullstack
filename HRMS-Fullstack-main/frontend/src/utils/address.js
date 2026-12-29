/** Addresses are saved as { flat, street, city, state, country, pincode }. Older records hold plain text. */
const PARTS = ['flat', 'street', 'area', 'city', 'state', 'country', 'pincode'];

export function readAddress(value) {
  if (value && typeof value === 'object') return value;
  return value ? { street: String(value) } : {};
}

export function addressText(value) {
  const address = readAddress(value);
  return PARTS.map((part) => String(address[part] || '').trim()).filter(Boolean).join(', ');
}

/** The house and street part only, for forms that ask for city, state and PIN separately. */
export function streetText(value) {
  const address = readAddress(value);
  return ['flat', 'street', 'area'].map((part) => String(address[part] || '').trim()).filter(Boolean).join(', ');
}

/** Puts an edited street line back without losing the parts the form did not show. */
export function withStreet(previous, street, rest = {}) {
  const address = readAddress(previous);
  if (streetText(address) === street) return { ...address, ...rest };
  return { ...address, flat: '', area: '', street, ...rest };
}
