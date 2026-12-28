/**
 * Replaces the built-in sample company ("Nexora") with the signed-in organization from
 * PostgreSQL (/api/v1/organization). Statutory numbers (PAN, TAN, GSTIN, PF, ESI) are only
 * shown when the organization has saved them in its settings; sample values are cleared.
 */
import { apiClient, hasBackendSession } from "../../../api/index.js";
import { COMPANY_CONFIG } from "../data/mockDb.js";
import { SEED_COMPANIES } from "../data/companyStore.js";

const STATUTORY_KEYS = ["legalName", "cin", "pan", "tan", "gstin", "epfRegistration", "esicRegistration",
  "address", "city", "state", "pincode", "phone", "supportEmail", "payrollEmail", "domain"];

let loaded = false;

export async function syncCompanyIdentityFromApi() {
  if (!hasBackendSession()) return COMPANY_CONFIG;
  try {
    const res = await apiClient.get("/v1/organization");
    const org = res?.data || {};
    if (!org.name) return COMPANY_CONFIG;
    const cfg = org.config && typeof org.config === "object" ? org.config : {};
    if (!loaded) {
      STATUTORY_KEYS.forEach((k) => { COMPANY_CONFIG[k] = ""; });
      loaded = true;
    }
    Object.assign(COMPANY_CONFIG, {
      name: org.name,
      brandName: org.name,
      legalName: cfg.legalName || org.name,
      domain: org.domain || "",
      location: [cfg.city, cfg.state].filter(Boolean).join(", "),
    });
    STATUTORY_KEYS.forEach((k) => { if (cfg[k]) COMPANY_CONFIG[k] = cfg[k]; });
    if (SEED_COMPANIES[0]) {
      SEED_COMPANIES[0].name = org.name;
      SEED_COMPANIES[0].city = cfg.city || "";
      SEED_COMPANIES[0].state = cfg.state || "";
    }
  } catch (e) {
    console.warn("Unable to load organization details:", e);
  }
  return COMPANY_CONFIG;
}
