import React, { useMemo, useRef, useState } from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { Icon } from '../components/Icon.jsx';

const GENDERS = ['Male', 'Female', 'Non-binary', 'Prefer not to say'];
const PHOTO_LIMIT_MB = 2;
const DEFAULT_ORG = 'Technomold IT Solutions Pvt Ltd';

function getInitials(name) {
  return String(name || 'HR')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('') || 'HR';
}

function formatJoiningDate(raw) {
  if (!raw) return 'Not provided';
  const str = String(raw).trim();
  const parsed = new Date(/^\d{4}-\d{2}-\d{2}$/.test(str) ? `${str}T00:00:00` : str);
  if (Number.isNaN(parsed.getTime())) return str;
  return new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(parsed);
}

function compressImage(file, maxSize = 512) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => {
      const img = new Image();
      img.onload = () => {
        let { width, height } = img;
        if (width > height) {
          if (width > maxSize) {
            height = Math.round((height * maxSize) / width);
            width = maxSize;
          }
        } else if (height > maxSize) {
          width = Math.round((width * maxSize) / height);
          height = maxSize;
        }
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0, width, height);
        try {
          resolve(canvas.toDataURL('image/webp', 0.9));
        } catch {
          resolve(canvas.toDataURL('image/jpeg', 0.88));
        }
      };
      img.onerror = () => reject(new Error('Could not decode the selected image.'));
      img.src = e.target.result;
    };
    reader.onerror = () => reject(new Error('Could not read the image file.'));
    reader.readAsDataURL(file);
  });
}

function readProfileData(user) {
  const meta = user?.profile || {};
  const fullName = String(user?.name || '').trim();
  const parts = fullName.split(/\s+/).filter(Boolean);
  const firstName = meta.firstName || user?.firstName || parts[0] || '';
  const lastName = meta.lastName || user?.lastName || parts.slice(1).join(' ') || '';

  return {
    firstName,
    lastName,
    fullName: fullName || [firstName, lastName].filter(Boolean).join(' ') || 'HR User',
    dateOfBirth: meta.dateOfBirth || user?.dateOfBirth || '',
    gender: meta.gender || user?.gender || '',
    officialEmail: user?.email || '',
    personalEmail: meta.personalEmail || user?.personalEmail || '',
    mobile: user?.phone || meta.mobile || meta.phone || '',
    employeeId: user?.employeeId || user?.employee_id || '',
    department: user?.department || user?.dept || meta.department || 'Human Resources',
    designation: user?.designation || user?.role || meta.designation || 'HR Lead',
    organization: user?.companyName || user?.company_name || meta.organization || DEFAULT_ORG,
    workLocation: meta.workLocation || meta.location || user?.location || 'Hyderabad, Telangana',
    joiningDate: meta.joiningDate || user?.joiningDate || '',
    reportingManager: meta.reportingManager || user?.reportingManager || '',
    employmentType: meta.employmentType || user?.employmentType || 'Full-Time',
    status: user?.accountStatus || user?.status || 'Active',
    avatarUrl: user?.avatarUrl || meta.avatarUrl || null,
  };
}

function DetailItem({ label, value }) {
  const display = String(value || '').trim();
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-semibold uppercase tracking-wider text-muted">
        {label}
      </dt>
      <dd
        className={`mt-1 text-sm font-medium break-words ${
          display ? 'text-ink' : 'text-muted italic'
        }`}
      >
        {display || 'Not provided'}
      </dd>
    </div>
  );
}

function SummaryCard({ icon, label, value }) {
  return (
    <div className="hr-surface-elevated rounded-2xl p-4 flex items-start gap-3 min-w-0">
      <div className="w-9 h-9 rounded-xl hr-tint-accent flex items-center justify-center shrink-0">
        <Icon name={icon} className="w-4 h-4" />
      </div>
      <div className="min-w-0">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted">
          {label}
        </p>
        <p className="mt-1 text-sm font-semibold text-ink break-words tabular-nums">
          {value || 'Not provided'}
        </p>
      </div>
    </div>
  );
}

export const MyProfileView = ({ onTriggerToast }) => {
  const { user, updateProfile, updateAvatar } = useAuth();
  const fileInputRef = useRef(null);

  const info = useMemo(() => readProfileData(user), [user]);

  const [isEditing, setIsEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploadingPhoto, setUploadingPhoto] = useState(false);
  const [formError, setFormError] = useState('');
  const [draft, setDraft] = useState(() => ({
    firstName: info.firstName,
    lastName: info.lastName,
    dateOfBirth: info.dateOfBirth,
    gender: info.gender,
    personalEmail: info.personalEmail,
    mobile: info.mobile,
  }));

  const startEditing = () => {
    setDraft({
      firstName: info.firstName,
      lastName: info.lastName,
      dateOfBirth: info.dateOfBirth,
      gender: info.gender,
      personalEmail: info.personalEmail,
      mobile: info.mobile,
    });
    setFormError('');
    setIsEditing(true);
  };

  const cancelEditing = () => {
    setFormError('');
    setIsEditing(false);
  };

  const updateField = (key, value) => {
    setDraft((prev) => ({ ...prev, [key]: value }));
    if (formError) setFormError('');
  };

  const handleSave = async (e) => {
    e.preventDefault();
    const first = draft.firstName.trim();
    const last = draft.lastName.trim();
    const fullName = [first, last].filter(Boolean).join(' ').trim();
    const personalEmail = draft.personalEmail.trim();
    const mobile = draft.mobile.trim();
    const digits = mobile.replace(/\D/g, '').length;

    if (!first) {
      setFormError('First name is required.');
      return;
    }
    if (personalEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(personalEmail)) {
      setFormError('Please enter a valid personal email address.');
      return;
    }
    if (mobile && (digits < 7 || digits > 15)) {
      setFormError('Please enter a valid mobile number.');
      return;
    }
    if (draft.dateOfBirth && new Date(`${draft.dateOfBirth}T00:00:00`) > new Date()) {
      setFormError('Date of birth cannot be in the future.');
      return;
    }

    setSaving(true);
    setFormError('');
    try {
      await updateProfile({
        name: fullName,
        firstName: first,
        lastName: last,
        dateOfBirth: draft.dateOfBirth,
        gender: draft.gender,
        personalEmail,
        phone: mobile,
        mobile,
      });
      setIsEditing(false);
      onTriggerToast?.('Profile updated successfully.');
    } catch (err) {
      setFormError(err?.message || 'Unable to save profile changes.');
    } finally {
      setSaving(false);
    }
  };

  const handlePhotoChange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;

    const allowed = ['image/jpeg', 'image/jpg', 'image/png', 'image/webp'];
    if (!allowed.includes(file.type)) {
      onTriggerToast?.('Please choose a JPG, PNG, or WebP image.');
      return;
    }
    if (file.size > PHOTO_LIMIT_MB * 1024 * 1024) {
      onTriggerToast?.(`Photo must be smaller than ${PHOTO_LIMIT_MB} MB.`);
      return;
    }

    setUploadingPhoto(true);
    try {
      const dataUrl = await compressImage(file);
      await updateAvatar(dataUrl);
      onTriggerToast?.('Profile photo updated.');
    } catch (err) {
      onTriggerToast?.(err?.message || 'Unable to update profile photo.');
    } finally {
      setUploadingPhoto(false);
    }
  };

  const handleRemovePhoto = async () => {
    setUploadingPhoto(true);
    try {
      await updateAvatar(null);
      onTriggerToast?.('Profile photo removed.');
    } catch (err) {
      onTriggerToast?.(err?.message || 'Unable to remove profile photo.');
    } finally {
      setUploadingPhoto(false);
    }
  };

  const statusActive = String(info.status || 'Active').toLowerCase() === 'active';
  const inputClass =
    'hr-input w-full h-10 rounded-xl px-3.5 text-sm focus:outline-none transition';

  return (
    <div className="w-full min-w-0 flex flex-col gap-4">
      {/* TOP PROFILE HEADER CARD */}
      <section className="hr-surface-elevated rounded-2xl p-5 sm:p-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-center gap-4 min-w-0">
            <div className="w-16 h-16 sm:w-20 sm:h-20 rounded-2xl hr-tint-accent flex items-center justify-center font-display font-bold text-xl sm:text-2xl overflow-hidden shrink-0">
              {info.avatarUrl ? (
                <img
                  src={info.avatarUrl}
                  alt={info.fullName}
                  className="w-full h-full object-cover"
                />
              ) : (
                getInitials(info.fullName)
              )}
            </div>

            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="font-display font-bold text-xl text-ink tracking-tight leading-snug">
                  {info.fullName}
                </h2>
                <span
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold leading-none ${
                    statusActive ? 'hr-tint-good' : 'hr-tint-warn'
                  }`}
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-current" />
                  {statusActive ? 'Active' : info.status}
                </span>
              </div>
              <p className="text-sm text-muted mt-1">{info.designation}</p>
              <p className="text-xs text-muted mt-0.5 truncate">
                {info.organization}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handlePhotoChange}
              className="hidden"
            />

            <button
              type="button"
              disabled={uploadingPhoto}
              onClick={() => fileInputRef.current?.click()}
              className="hr-surface-soft inline-flex items-center justify-center gap-2 h-9 px-3.5 rounded-xl text-xs font-semibold text-ink hover:text-accent transition cursor-pointer disabled:opacity-50"
            >
              <Icon name="camera" className="w-3.5 h-3.5" />
              {uploadingPhoto ? 'Uploading…' : 'Change Photo'}
            </button>

            {info.avatarUrl && (
              <button
                type="button"
                disabled={uploadingPhoto}
                onClick={handleRemovePhoto}
                className="hr-surface-soft inline-flex items-center justify-center gap-1.5 h-9 px-3 rounded-xl text-xs font-medium text-muted hover:text-bad transition cursor-pointer disabled:opacity-50"
                title="Remove photo"
              >
                <Icon name="trash-2" className="w-3.5 h-3.5" />
                Remove
              </button>
            )}

            {!isEditing ? (
              <button
                type="button"
                onClick={startEditing}
                className="inline-flex items-center justify-center gap-2 h-9 px-4 rounded-xl bg-accent text-on-accent text-xs font-semibold shadow-sm hover:brightness-105 active:scale-[0.99] transition cursor-pointer"
              >
                <Icon name="edit" className="w-3.5 h-3.5" />
                Edit Profile
              </button>
            ) : (
              <button
                type="button"
                onClick={cancelEditing}
                className="hr-surface-soft inline-flex items-center justify-center gap-1.5 h-9 px-3.5 rounded-xl text-xs font-semibold text-ink hover:text-accent transition cursor-pointer"
              >
                <Icon name="x" className="w-3.5 h-3.5" />
                Cancel
              </button>
            )}
          </div>
        </div>
      </section>

      {/* 4-COLUMN SUMMARY STRIP */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <SummaryCard
          icon="shield"
          label="Employee ID"
          value={info.employeeId || 'Not provided'}
        />
        <SummaryCard
          icon="users"
          label="Department"
          value={info.department}
        />
        <SummaryCard
          icon="map-pin"
          label="Work Location"
          value={info.workLocation}
        />
        <SummaryCard
          icon="calendar"
          label="Joining Date"
          value={formatJoiningDate(info.joiningDate)}
        />
      </div>

      {/* DETAILED SECTIONS */}
      <form onSubmit={handleSave} className="flex flex-col gap-4">
        {formError && (
          <div className="hr-tint-bad rounded-xl px-4 py-3 text-xs font-medium">
            {formError}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* PERSONAL INFORMATION */}
          <section className="hr-surface-elevated rounded-2xl p-5 sm:p-6 flex flex-col gap-5">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl hr-tint-accent flex items-center justify-center shrink-0">
                <Icon name="user" className="w-4 h-4" />
              </div>
              <div>
                <h3 className="font-display font-semibold text-base text-ink leading-tight">
                  Personal Information
                </h3>
                <p className="text-xs text-muted mt-0.5">
                  Your basic identity details
                </p>
              </div>
            </div>

            {isEditing ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">First Name *</span>
                  <input
                    type="text"
                    required
                    value={draft.firstName}
                    onChange={(e) => updateField('firstName', e.target.value)}
                    className={inputClass}
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">Last Name</span>
                  <input
                    type="text"
                    value={draft.lastName}
                    onChange={(e) => updateField('lastName', e.target.value)}
                    className={inputClass}
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">Date of Birth</span>
                  <input
                    type="date"
                    value={draft.dateOfBirth}
                    onChange={(e) => updateField('dateOfBirth', e.target.value)}
                    className={inputClass}
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">Gender</span>
                  <select
                    value={draft.gender}
                    onChange={(e) => updateField('gender', e.target.value)}
                    className={inputClass}
                  >
                    <option value="">Select gender</option>
                    {GENDERS.map((g) => (
                      <option key={g} value={g}>
                        {g}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            ) : (
              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                <DetailItem label="First Name" value={info.firstName} />
                <DetailItem label="Last Name" value={info.lastName} />
                <DetailItem label="Full Name" value={info.fullName} />
                <DetailItem
                  label="Date of Birth"
                  value={info.dateOfBirth ? formatJoiningDate(info.dateOfBirth) : ''}
                />
                <DetailItem label="Gender" value={info.gender} />
              </dl>
            )}
          </section>

          {/* CONTACT INFORMATION */}
          <section className="hr-surface-elevated rounded-2xl p-5 sm:p-6 flex flex-col gap-5">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl hr-tint-accent flex items-center justify-center shrink-0">
                <Icon name="mail" className="w-4 h-4" />
              </div>
              <div>
                <h3 className="font-display font-semibold text-base text-ink leading-tight">
                  Contact Information
                </h3>
                <p className="text-xs text-muted mt-0.5">
                  Official and personal contact details
                </p>
              </div>
            </div>

            {isEditing ? (
              <div className="grid grid-cols-1 gap-4">
                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">
                    Official Email (read-only)
                  </span>
                  <input
                    type="email"
                    disabled
                    value={info.officialEmail}
                    className={`${inputClass} opacity-65 cursor-not-allowed`}
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">Personal Email</span>
                  <input
                    type="email"
                    placeholder="name@example.com"
                    value={draft.personalEmail}
                    onChange={(e) => updateField('personalEmail', e.target.value)}
                    className={inputClass}
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="text-xs font-semibold text-muted">Mobile Number</span>
                  <input
                    type="tel"
                    placeholder="+91 98765 43210"
                    value={draft.mobile}
                    onChange={(e) => updateField('mobile', e.target.value)}
                    className={inputClass}
                  />
                </label>
              </div>
            ) : (
              <dl className="grid grid-cols-1 gap-5">
                <DetailItem label="Official Email" value={info.officialEmail} />
                <DetailItem label="Personal Email" value={info.personalEmail} />
                <DetailItem label="Mobile Number" value={info.mobile} />
              </dl>
            )}
          </section>
        </div>

        {/* COMPANY & EMPLOYMENT DETAILS */}
        <section className="hr-surface-elevated rounded-2xl p-5 sm:p-6 flex flex-col gap-5">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl hr-tint-accent flex items-center justify-center shrink-0">
              <Icon name="briefcase" className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-display font-semibold text-base text-ink leading-tight">
                Company & Employment Details
              </h3>
              <p className="text-xs text-muted mt-0.5">
                Organization and role assignment synced from your account
              </p>
            </div>
          </div>

          <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
            <DetailItem label="Organization" value={info.organization} />
            <DetailItem label="Employee ID" value={info.employeeId} />
            <DetailItem label="Department" value={info.department} />
            <DetailItem label="Designation / Role" value={info.designation} />
            <DetailItem label="Reporting Manager" value={info.reportingManager} />
            <DetailItem label="Work Location" value={info.workLocation} />
            <DetailItem label="Employment Type" value={info.employmentType} />
            <DetailItem
              label="Joining Date"
              value={info.joiningDate ? formatJoiningDate(info.joiningDate) : ''}
            />
          </dl>
        </section>

        {isEditing && (
          <div className="flex flex-wrap items-center justify-end gap-2.5 pt-1">
            <button
              type="button"
              onClick={cancelEditing}
              className="hr-surface-soft inline-flex items-center justify-center gap-1.5 h-10 px-4 rounded-xl text-xs font-semibold text-ink hover:text-accent transition cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center justify-center gap-2 h-10 px-5 rounded-xl bg-accent text-on-accent text-xs font-semibold shadow-sm hover:brightness-105 active:scale-[0.99] transition cursor-pointer disabled:opacity-50"
            >
              <Icon name="check" className="w-4 h-4" />
              {saving ? 'Saving…' : 'Save Changes'}
            </button>
          </div>
        )}
      </form>
    </div>
  );
};

export default MyProfileView;
