import type { Locale } from "@/lib/i18n";

export type StatusTone = "neutral" | "info" | "success" | "warning" | "error";

export interface StatusPresentation {
  label: string;
  tone: StatusTone;
  isTerminal?: boolean;
}

const EXECUTION_STATUS_MAP: Record<string, { en: string; hi: string; tone: StatusTone; terminal: boolean }> = {
  PENDING: { en: "Pending", hi: "लंबित", tone: "neutral", terminal: false },
  PLANNING: { en: "Planning", hi: "योजना बना रहा है", tone: "info", terminal: false },
  RUNNING: { en: "Running", hi: "चल रहा है", tone: "info", terminal: false },
  VALIDATING: { en: "Validating", hi: "सत्यापन", tone: "info", terminal: false },
  COMPLETED: { en: "Completed", hi: "पूर्ण", tone: "success", terminal: true },
  PARTIAL: { en: "Partial Results", hi: "आंशिक परिणाम", tone: "warning", terminal: true },
  FAILED: { en: "Failed", hi: "विफल", tone: "error", terminal: true },
  CANCELLED: { en: "Cancelled", hi: "रद्द", tone: "warning", terminal: true },
};

const GENERIC_STATUS_MAP: Record<string, { en: string; hi: string; tone: StatusTone }> = {
  READY: { en: "Ready", hi: "तैयार", tone: "neutral" },
  SUCCEEDED: { en: "Succeeded", hi: "सफल", tone: "success" },
  BLOCKED: { en: "Blocked", hi: "अवरुद्ध", tone: "warning" },
  SKIPPED: { en: "Skipped", hi: "छोड़ा गया", tone: "neutral" },
  EXTRACTED: { en: "Extracted", hi: "निष्कर्षित", tone: "success" },
  NOT_EXTRACTED: { en: "Not Extracted", hi: "निष्कर्षित नहीं", tone: "neutral" },
  VERIFIED: { en: "Verified", hi: "सत्यापित", tone: "success" },
  UNVERIFIED: { en: "Unverified", hi: "असत्यापित", tone: "warning" },
  QUOTE_MISMATCH: { en: "Quote Mismatch", hi: "उद्धरण बेमेल", tone: "error" },
  SOURCE_UNAVAILABLE: { en: "Source Unavailable", hi: "स्रोत अनुपलब्ध", tone: "error" },
  SUPPORTED: { en: "Supported", hi: "समर्थित", tone: "success" },
  PARTIALLY_SUPPORTED: { en: "Partially Supported", hi: "आंशिक समर्थित", tone: "warning" },
  CONTRADICTED: { en: "Contradicted", hi: "विरोधाभासी", tone: "error" },
  UNSUPPORTED: { en: "Unsupported", hi: "असमर्थित", tone: "error" },
  INSUFFICIENT_EVIDENCE: { en: "Insufficient Evidence", hi: "अपर्याप्त साक्ष्य", tone: "warning" },
  COMPLETED_WITH_LIMITATIONS: {
    en: "Completed with Limitations",
    hi: "सीमाओं के साथ पूर्ण",
    tone: "warning",
  },
  VALIDATION_FAILED: { en: "Validation Failed", hi: "सत्यापन विफल", tone: "error" },
  VALID: { en: "Valid Citation", hi: "वैध उद्धरण", tone: "success" },
  INVALID_SOURCE: { en: "Invalid Source", hi: "अमान्य स्रोत", tone: "error" },
  INVALID_EVIDENCE: { en: "Invalid Evidence", hi: "अमान्य साक्ष्य", tone: "error" },
  UNSUPPORTED_CLAIM: { en: "Unsupported Claim", hi: "असमर्थित दावा", tone: "error" },
  CROSS_EXECUTION_REFERENCE: { en: "Cross-Execution Ref", hi: "अवैध संदर्भ", tone: "error" },
  INSUFFICIENT_METADATA: { en: "Insufficient Metadata", hi: "अपर्याप्त मेटाडेटा", tone: "warning" },
  UNRESOLVED: { en: "Unresolved Conflict", hi: "अनसुलझा विरोधाभास", tone: "error" },
  CONTEXTUALLY_EXPLAINED: { en: "Contextually Explained", hi: "संदर्भ स्पष्ट", tone: "info" },
  POTENTIAL_CONFLICT: { en: "Potential Conflict", hi: "संभावित विरोधाभास", tone: "warning" },
  HIGH: { en: "High", hi: "उच्च", tone: "error" },
  MEDIUM: { en: "Medium", hi: "मध्यम", tone: "warning" },
  LOW: { en: "Low", hi: "निम्न", tone: "neutral" },
  healthy: { en: "Healthy", hi: "स्वस्थ", tone: "success" },
  ready: { en: "Ready", hi: "तैयार", tone: "success" },
  alive: { en: "Alive", hi: "सक्रिय", tone: "success" },
  configured: { en: "Configured", hi: "कॉन्फ़िगर", tone: "success" },
  degraded: { en: "Degraded", hi: "सीमित", tone: "warning" },
  unhealthy: { en: "Unhealthy", hi: "अस्वस्थ", tone: "error" },
  unready: { en: "Unready", hi: "तैयार नहीं", tone: "error" },
};

export function isTerminalExecutionStatus(status: string | undefined | null): boolean {
  if (!status) {
    return false;
  }
  const entry = EXECUTION_STATUS_MAP[status];
  return entry ? entry.terminal : false;
}

export function getStatusPresentation(
  status: string | undefined | null,
  locale: Locale = "en",
): StatusPresentation {
  if (!status) {
    return { label: locale === "hi" ? "अज्ञात" : "Unknown", tone: "neutral", isTerminal: false };
  }
  const execEntry = EXECUTION_STATUS_MAP[status];
  if (execEntry) {
    return {
      label: execEntry[locale],
      tone: execEntry.tone,
      isTerminal: execEntry.terminal,
    };
  }
  const generic = GENERIC_STATUS_MAP[status];
  if (generic) {
    return {
      label: generic[locale],
      tone: generic.tone,
    };
  }
  return {
    label: status.replace(/_/g, " "),
    tone: "neutral",
  };
}
