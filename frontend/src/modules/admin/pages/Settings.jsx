import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Building2, CalendarDays, Clock, Palette, Save, ShieldCheck, User } from "lucide-react";
import { apiClient } from "../../../api/index.js";
import { AppearanceSettings } from "../../../components/AppearanceSettings.jsx";
import { useLiveData, useLiveRefresh } from "../../../hooks/useLiveData.js";
import MyProfile from "../../../shared/MyProfile.jsx";
import Security from "../../../shared/Security.jsx";
import { readAttendanceSettings, saveAttendanceSettings } from "../services/attendanceSettings";
import "../style/Settings.css";

const TABS = [
  { name: "Company", icon: Building2 },
  { name: "Profile", icon: User },
  { name: "Appearance", icon: Palette },
  { name: "Working Hours", icon: Clock },
  { name: "Leave Policy", icon: CalendarDays },
  { name: "Security", icon: ShieldCheck },
];
const COMPANY_FIELDS = [["name", "Company Name", "text"], ["email", "Company Email", "email"], ["phone", "Contact Number", "tel"], ["address", "Company Address", "text"]];

const loadCompany = async () => {
  const { data = {} } = await apiClient.get("/v1/organization");
  const config = data.config || {};
  return { name: data.name || "", email: config.email || "", phone: config.phone || "", address: config.address || "" };
};
const loadBalances = async () => (await apiClient.get("/v1/leaves/policy")).data || [];

function Heading({ title, children }) {
  return <div className="settings-section-title"><h2>{title}</h2><p>{children}</p></div>;
}

function SaveArea({ message, busy }) {
  return (
    <div className="settings-save-area">
      <span className="settings-save-message" role="status">{message}</span>
      <button type="submit" className="settings-save-btn" disabled={busy}><Save size={16} />{busy ? "Saving..." : "Save Settings"}</button>
    </div>
  );
}

function CompanyTab() {
  const { data: company, loading, error, reload } = useLiveData(loadCompany, ["organization", "settings"], null);
  const [draft, setDraft] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const form = { ...company, ...draft };

  const save = async (event) => {
    event.preventDefault();
    if (!form.name.trim()) return setMessage("Enter the company name.");
    setBusy(true);
    try {
      await apiClient.put("/v1/organization", { name: form.name.trim(), config: { email: form.email.trim(), phone: form.phone.trim(), address: form.address.trim() } });
      await reload();
      setDraft(null);
      setMessage("Company details saved for everyone.");
    } catch (err) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
    return undefined;
  };

  return (
    <form onSubmit={save}>
      <Heading title="Company Information">Manage your organization details. More fields are on the <Link to="/admin/organization">Organization Profile</Link> page.</Heading>
      {error && <p role="alert">{error}</p>}
      {loading && !company ? <p>Loading company details...</p> : (
        <div className="settings-form-grid">
          {COMPANY_FIELDS.map(([key, label, type]) => (
            <label className="settings-field" key={key}><span>{label}</span>
              <input type={type} value={form[key] || ""} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
            </label>
          ))}
        </div>
      )}
      <SaveArea message={message} busy={busy || !company} />
    </form>
  );
}

function WorkingHoursTab() {
  const [saved, setSaved] = useState(readAttendanceSettings);
  const [draft, setDraft] = useState(null);
  const [message, setMessage] = useState("");
  const form = { ...saved, ...draft };
  const set = (key) => (e) => setDraft({ ...draft, [key]: e.target.value });
  useLiveRefresh(() => setSaved(readAttendanceSettings()), ["state", "settings"]);

  const save = (event) => {
    event.preventDefault();
    try {
      setSaved(saveAttendanceSettings(form));
      setDraft(null);
      setMessage("Working hours saved for the whole company.");
    } catch (error) {
      setMessage(error.message);
    }
  };

  return (
    <form onSubmit={save}>
      <Heading title="Working Hours">Office times used by the Attendance page and the dashboard.</Heading>
      <div className="settings-form-grid">
        {[["start", "Office Start Time"], ["end", "Office End Time"], ["lateAfter", "Late Arrival Threshold"]].map(([key, label]) => (
          <label className="settings-field" key={key}><span>{label}</span><input type="time" value={form[key]} onChange={set(key)} /></label>
        ))}
        <label className="settings-field"><span>Company Timezone</span>
          <select value={form.timezone} onChange={set("timezone")}>
            <option value="Asia/Kolkata">Asia/Kolkata (India Standard Time)</option>
            <option value="UTC">UTC</option>
            <option value="Europe/London">Europe/London</option>
            <option value="America/New_York">America/New_York</option>
          </select>
        </label>
        <label className="settings-field"><span>Working Days</span>
          <select value={form.workingDays} onChange={set("workingDays")}><option>Monday - Friday</option><option>Monday - Saturday</option><option>All Days</option></select>
        </label>
      </div>
      <SaveArea message={message} />
    </form>
  );
}

function LeavePolicyTab() {
  const { data, loading, error } = useLiveData(loadBalances, ["leaves", "state", "settings"]);
  return (
    <>
      <Heading title="Leave Policy">Days per year used for every employee&apos;s balance. Change them under <Link to="/admin/hr-configuration?tab=leave">HR Configuration</Link>.</Heading>
      {error && <p role="alert">{error}</p>}
      {loading && !data.length ? <p>Loading leave policy...</p> : (
        <div className="settings-form-grid">
          {data.map((row) => (
            <div className="settings-field" key={row.type}><span>{row.name}</span><strong>{row.annual === null ? "No limit" : `${row.annual} days`}</strong></div>
          ))}
        </div>
      )}
    </>
  );
}

const PANELS = {
  Company: CompanyTab,
  Profile: MyProfile,
  Appearance: AppearanceSettings,
  "Working Hours": WorkingHoursTab,
  "Leave Policy": LeavePolicyTab,
  Security,
};

export default function Settings() {
  const [params, setParams] = useSearchParams();
  const active = PANELS[params.get("tab")] ? params.get("tab") : "Company";
  const Panel = PANELS[active];

  return (
    <div className="settings-page">
      <div className="settings-layout">
        <aside className="settings-tabs">
          {TABS.map(({ name, icon: Icon }) => (
            <button key={name} type="button" className={`settings-tab ${active === name ? "active" : ""}`} onClick={() => setParams({ tab: name })}>
              <Icon size={18} /><span>{name}</span>
            </button>
          ))}
        </aside>
        <section className="settings-content"><Panel /></section>
      </div>
    </div>
  );
}
