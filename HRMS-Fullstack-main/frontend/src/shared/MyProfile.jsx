import React, { useEffect, useMemo, useState } from 'react';
import { useAuth } from '../auth/AuthContext.jsx';
import { streetText, withStreet, readAddress } from '../utils/address.js';
import { Button, Field, Message, Panel } from './ui.jsx';

const GENDERS = ['Male', 'Female', 'Non-binary', 'Prefer not to say'];
const BLOOD_GROUPS = ['O+', 'O-', 'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-'];
const MARITAL = ['Single', 'Married', 'Other'];
const PHOTO_LIMIT_MB = 2;

function readForm(user) {
  const profile = user?.profile || {};
  const contact = profile.emergencyContacts?.[0] || {};
  const bank = profile.bank || {};
  const place = readAddress(profile.currentAddress);
  return {
    name: user?.name || '',
    phone: user?.phone || profile.mobile || '',
    personalEmail: profile.personalEmail || '',
    dateOfBirth: profile.dateOfBirth || '',
    gender: profile.gender || '',
    bloodGroup: profile.bloodGroup || '',
    maritalStatus: profile.maritalStatus || '',
    nationality: profile.nationality || '',
    currentStreet: streetText(profile.currentAddress),
    city: place.city || profile.city || '',
    state: place.state || profile.state || '',
    pincode: place.pincode || profile.pincode || '',
    permanentStreet: streetText(profile.permanentAddress),
    contactName: contact.name || '',
    contactRelation: contact.relation || '',
    contactPhone: contact.phone || '',
    holderName: bank.holderName || '',
    bankName: bank.bankName || '',
    accountNumber: bank.accountNumber || '',
    ifsc: bank.ifsc || '',
    branch: bank.branch || '',
  };
}

/** Sends only what the person changed, so another person's newer edit is never overwritten. */
function changedDetails(form, before, profile) {
  const changed = (...keys) => keys.some((key) => form[key] !== before[key]);
  const updates = {};
  ['personalEmail', 'dateOfBirth', 'gender', 'bloodGroup', 'maritalStatus', 'nationality'].forEach((key) => {
    if (changed(key)) updates[key] = form[key];
  });
  if (changed('name')) updates.name = form.name.trim();
  if (changed('phone')) updates.phone = updates.mobile = form.phone.trim();
  if (changed('currentStreet', 'city', 'state', 'pincode')) {
    const place = { city: form.city, state: form.state, pincode: form.pincode };
    Object.assign(updates, place, { currentAddress: withStreet(profile.currentAddress, form.currentStreet, place) });
  }
  if (changed('permanentStreet')) updates.permanentAddress = withStreet(profile.permanentAddress, form.permanentStreet);
  if (changed('contactName', 'contactRelation', 'contactPhone')) {
    const first = {
      ...(profile.emergencyContacts?.[0] || {}),
      name: form.contactName.trim(),
      relation: form.contactRelation.trim(),
      relationship: form.contactRelation.trim(),
      phone: form.contactPhone.trim(),
      mobile: form.contactPhone.trim(),
    };
    updates.emergencyContacts = [first, ...(profile.emergencyContacts || []).slice(1)];
  }
  if (changed('holderName', 'bankName', 'accountNumber', 'ifsc', 'branch')) {
    updates.bank = {
      holderName: form.holderName.trim(),
      bankName: form.bankName.trim(),
      accountNumber: form.accountNumber.trim(),
      ifsc: form.ifsc.trim().toUpperCase(),
      branch: form.branch.trim(),
    };
  }
  return updates;
}

function checkForm(form) {
  const digits = (value) => value.replace(/\D/g, '').length;
  if (!form.name.trim()) return 'Enter your full name.';
  if (form.phone && (digits(form.phone) < 7 || digits(form.phone) > 15)) return 'Enter a valid mobile number.';
  if (form.personalEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.personalEmail)) return 'Enter a valid personal email.';
  if (form.dateOfBirth && new Date(`${form.dateOfBirth}T00:00:00`) > new Date()) return 'The date of birth cannot be in the future.';
  if (form.pincode && !/^\d{6}$/.test(form.pincode)) return 'The PIN code must have 6 digits.';
  if (form.contactPhone && digits(form.contactPhone) < 7) return 'Enter a valid emergency contact number.';
  if (form.ifsc && !/^[A-Za-z]{4}0[A-Za-z0-9]{6}$/.test(form.ifsc.trim())) return 'Enter a valid IFSC code, such as HDFC0001234.';
  return '';
}

const readFile = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error('The photo could not be read.'));
  reader.readAsDataURL(file);
});

function Photo({ user, updateAvatar }) {
  const [message, setMessage] = useState({});
  const change = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) return setMessage({ error: 'Choose a JPG, PNG or WebP photo.' });
    if (file.size > PHOTO_LIMIT_MB * 1024 * 1024) return setMessage({ error: `The photo must be smaller than ${PHOTO_LIMIT_MB} MB.` });
    try {
      await updateAvatar(await readFile(file));
      setMessage({ success: 'Photo saved.' });
    } catch (err) {
      setMessage({ error: err.message });
    }
  };
  const remove = async () => {
    try {
      await updateAvatar(null);
      setMessage({ success: 'Photo removed.' });
    } catch (err) {
      setMessage({ error: err.message });
    }
  };
  return (
    <div className="sh-row" style={{ gap: 14 }}>
      {user?.avatarUrl
        ? <img src={user.avatarUrl} alt="Your photo" className="sh-photo" />
        : <span className="sh-photo" aria-hidden="true">{(user?.name || '?').slice(0, 1).toUpperCase()}</span>}
      <label className="sh-btn">
        Change photo
        <input type="file" accept="image/jpeg,image/png,image/webp" onChange={change} className="sh-file" />
      </label>
      {user?.avatarUrl && <Button onClick={remove}>Remove photo</Button>}
      <Message {...message} />
    </div>
  );
}

function Employment({ user }) {
  const profile = user?.profile || {};
  const rows = [
    ['Employee ID', user?.employeeId],
    ['Work email', user?.email],
    ['Designation', user?.designation],
    ['Department', user?.department],
    ['Reporting manager', profile.reportingManager],
    ['Work location', profile.workLocation || profile.location],
    ['Joining date', profile.joiningDate || user?.joiningDate],
    ['Employment type', profile.employmentType],
  ];
  return (
    <Panel title="Employment" note="HR maintains these details. Raise a ticket if something is wrong." level={3}>
      <dl className="sh-lines">
        {rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || 'Not set'}</dd></div>)}
      </dl>
    </Panel>
  );
}

/** The signed-in person's own details. Every dashboard reads the same server record. */
export default function MyProfile() {
  const { user, updateProfile, updateAvatar } = useAuth();
  const saved = useMemo(() => readForm(user), [user]);
  const [edits, setEdits] = useState({});
  const [message, setMessage] = useState({});
  const [saving, setSaving] = useState(false);
  const form = { ...saved, ...edits };
  const dirty = Object.keys(edits).some((key) => edits[key] !== saved[key]);

  useEffect(() => { setEdits({}); }, [user?.employeeId]);

  const input = (key, label, props = {}) => (
    <Field label={label} wide={props.wide}>
      <input type={props.type || 'text'} value={form[key]} onChange={(e) => setEdits((prev) => ({ ...prev, [key]: e.target.value }))} />
    </Field>
  );
  const choice = (key, label, options) => (
    <Field label={label}>
      <select value={form[key]} onChange={(e) => setEdits((prev) => ({ ...prev, [key]: e.target.value }))}>
        <option value="">Not set</option>
        {[...new Set([...options, form[key]].filter(Boolean))].map((option) => <option key={option}>{option}</option>)}
      </select>
    </Field>
  );

  const save = async (event) => {
    event.preventDefault();
    const problem = checkForm(form);
    if (problem) return setMessage({ error: problem });
    setSaving(true);
    try {
      await updateProfile(changedDetails(form, saved, user?.profile || {}));
      setEdits({});
      setMessage({ success: 'Your details were saved.' });
    } catch (err) {
      setMessage({ error: err.message || 'Your details could not be saved.' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="sh-stack" onSubmit={save}>
      <Panel title="My profile" note="HR sees these changes straight away.">
        <Photo user={user} updateAvatar={updateAvatar} />
      </Panel>
      <Panel title="Personal details" level={3}>
        <div className="sh-grid">
          {input('name', 'Full name')}
          {input('phone', 'Mobile number', { type: 'tel' })}
          {input('personalEmail', 'Personal email', { type: 'email' })}
          {input('dateOfBirth', 'Date of birth', { type: 'date' })}
          {choice('gender', 'Gender', GENDERS)}
          {choice('bloodGroup', 'Blood group', BLOOD_GROUPS)}
          {choice('maritalStatus', 'Marital status', MARITAL)}
          {input('nationality', 'Nationality')}
          {input('currentStreet', 'Current address', { wide: true })}
          {input('city', 'City')}
          {input('state', 'State')}
          {input('pincode', 'PIN code')}
          {input('permanentStreet', 'Permanent address', { wide: true })}
        </div>
      </Panel>
      <Panel title="Emergency contact" level={3}>
        <div className="sh-grid">
          {input('contactName', 'Name')}
          {input('contactRelation', 'Relationship')}
          {input('contactPhone', 'Phone number', { type: 'tel' })}
        </div>
      </Panel>
      <Panel title="Bank account" note="Payroll pays your salary to this account." level={3}>
        <div className="sh-grid">
          {input('holderName', 'Account holder')}
          {input('bankName', 'Bank')}
          {input('accountNumber', 'Account number')}
          {input('ifsc', 'IFSC code')}
          {input('branch', 'Branch')}
        </div>
      </Panel>
      <Message {...message} />
      <div className="sh-row">
        <Button type="submit" tone="primary" disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save changes'}</Button>
        <Button disabled={!dirty || saving} onClick={() => { setEdits({}); setMessage({}); }}>Discard</Button>
      </div>
      <Employment user={user} />
    </form>
  );
}
