import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Locale = "en" | "hi";

const LOCALE_STORAGE_KEY = "rp.locale";

const DICTIONARY = {
  en: {
    brandName: "ResearchPilot",
    brandTagline: "Autonomous Research Intelligence",
    skipToContent: "Skip to main content",
    navHome: "Research Home",
    navWorkspace: "Workspace",
    navHistory: "Research History",
    navReports: "Saved Reports",
    navHealth: "System Health",
    navSettings: "Settings",
    navMenuToggle: "Toggle navigation menu",
    themeSun: "Sun (Light)",
    themeMoon: "Moon (Dark)",
    themeAuto: "Auto (6 AM–6 PM)",
    themeLabel: "Appearance",
    languageLabel: "Language",
    langEn: "English",
    langHi: "हिन्दी",
    sessionBadgeAnon: "Anonymous Scope",
    sessionBadgeUser: "Scoped Session",
    sessionBadgeBearer: "Signed Session",
    homeTitle: "Evidence-Backed Autonomous Research",
    homeSubtitle:
      "Formulate structured research plans, verify primary sources, detect conflicts, and inspect citation-grounded reports.",
    goalLabel: "Research Objective",
    goalPlaceholder:
      "Example: Compare Postgres MVCC vacuum tuning vs partitioned time-series tables for high-write OLTP workloads...",
    startResearch: "Start Research",
    startingResearch: "Starting execution...",
    validateOnly: "Check Input Gate",
    validatingInput: "Validating...",
    suggestedPrompts: "Example Research Objectives",
    recentActivity: "Recent Research Activity",
    recentReports: "Latest Saved Reports",
    workspaceStats: "Your Workspace Metrics",
    openAllHistory: "View all history",
    openAllReports: "View all reports",
    charCount: "Characters",
    emptyHistory: "No research executions found yet.",
    emptyReports: "No generated reports yet.",
    retryAction: "Retry",
    cancelExecution: "Cancel Execution",
    confirmCancelTitle: "Cancel Research Execution?",
    confirmCancelBody:
      "Cooperative cancellation stops pending and running tasks cleanly while preserving completed evidence collected so far.",
    confirmAction: "Confirm Cancellation",
    keepRunning: "Keep Running",
    pollingActive: "Live polling every 2.5s",
    pollingPaused: "Execution complete — polling stopped",
    pollingReconnecting: "Connection interrupted — retrying...",
    refreshNow: "Refresh now",
    viewResults: "View Results",
    viewReport: "Open Report",
    generateReport: "Generate Report",
    regenerateReport: "Regenerate Report",
    copyReport: "Copy Markdown",
    exportMarkdown: "Export .md",
    printReport: "Print Report",
    copyCitation: "Copy Citation",
    openSource: "Open Original Source",
    backToHome: "Back to Research Home",
    noAccessTitle: "Access Restricted",
    notFoundTitle: "Page Not Found",
  },
  hi: {
    brandName: "रिसर्चपायलट (ResearchPilot)",
    brandTagline: "स्वायत्त अनुसंधान बुद्धिमत्ता",
    skipToContent: "मुख्य सामग्री पर जाएँ",
    navHome: "अनुसंधान होम",
    navWorkspace: "कार्यक्षेत्र",
    navHistory: "अनुसंधान इतिहास",
    navReports: "सहेजी गई रिपोर्ट्स",
    navHealth: "सिस्टम स्वास्थ्य",
    navSettings: "सेटिंग्स",
    navMenuToggle: "नेविगेशन मेनू खोलें या बंद करें",
    themeSun: "सूर्य (लाइट)",
    themeMoon: "चंद्र (डार्क)",
    themeAuto: "ऑटो (सुबह 6–शाम 6)",
    themeLabel: "थीम मोड",
    languageLabel: "भाषा",
    langEn: "English",
    langHi: "हिन्दी",
    sessionBadgeAnon: "अनाम सत्र",
    sessionBadgeUser: "सत्र टोकन सक्रिय",
    sessionBadgeBearer: "हस्ताक्षरित सत्र",
    homeTitle: "साक्ष्य-आधारित स्वायत्त अनुसंधान",
    homeSubtitle:
      "संरचित अनुसंधान योजना बनाएँ, विश्वसनीय स्रोतों की पुष्टि करें, विरोधाभासों की पहचान करें और उद्धरण-प्रमाणित रिपोर्ट देखें।",
    goalLabel: "अनुसंधान लक्ष्य",
    goalPlaceholder:
      "उदाहरण: उच्च-लेखन OLTP कार्यभार के लिए PostgreSQL MVCC वैक्यूम ट्यूनिंग बनाम पार्टिशन्ड तालिकाओं की तुलना करें...",
    startResearch: "अनुसंधान प्रारंभ करें",
    startingResearch: "प्रक्रिया शुरू हो रही है...",
    validateOnly: "इनपुट जाँचें",
    validatingInput: "जाँच हो रही है...",
    suggestedPrompts: "उदाहरण अनुसंधान विषय",
    recentActivity: "हाल की अनुसंधान गतिविधि",
    recentReports: "नवीनतम रिपोर्ट्स",
    workspaceStats: "कार्यक्षेत्र आँकड़े",
    openAllHistory: "पूरा इतिहास देखें",
    openAllReports: "सभी रिपोर्ट्स देखें",
    charCount: "अक्षर",
    emptyHistory: "अभी तक कोई अनुसंधान कार्य नहीं मिला।",
    emptyReports: "अभी तक कोई रिपोर्ट तैयार नहीं हुई है।",
    retryAction: "पुनः प्रयास करें",
    cancelExecution: "अनुसंधान रद्द करें",
    confirmCancelTitle: "क्या अनुसंधान रद्द करें?",
    confirmCancelBody:
      "सहयोगात्मक रद्दीकरण शेष कार्यों को रोक देता है और अब तक एकत्रित साक्ष्य को सुरक्षित रखता है।",
    confirmAction: "रद्द करने की पुष्टि करें",
    keepRunning: "जारी रखें",
    pollingActive: "हर 2.5 सेकंड में लाइव अपडेट",
    pollingPaused: "कार्य पूर्ण — पोलिंग बंद",
    pollingReconnecting: "संपर्क बाधित — पुनः प्रयास हो रहा है...",
    refreshNow: "अभी रीफ़्रेश करें",
    viewResults: "परिणाम देखें",
    viewReport: "पूरी रिपोर्ट खोलें",
    generateReport: "रिपोर्ट बनाएँ",
    regenerateReport: "रिपोर्ट पुनः बनाएँ",
    copyReport: "मार्कडाउन कॉपी करें",
    exportMarkdown: ".md डाउनलोड करें",
    printReport: "रिपोर्ट प्रिंट करें",
    copyCitation: "उद्धरण कॉपी करें",
    openSource: "मूल स्रोत खोलें",
    backToHome: "अनुसंधान होम पर लौटें",
    noAccessTitle: "पहुँच प्रतिबंधित",
    notFoundTitle: "पृष्ठ नहीं मिला",
  },
} as const;

export type TranslationKey = keyof typeof DICTIONARY.en;

function readStoredLocale(): Locale {
  try {
    const raw = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (raw === "en" || raw === "hi") {
      return raw;
    }
  } catch {
    // Ignore
  }
  return "en";
}

export interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  t: (key: TranslationKey) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => readStoredLocale());

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next);
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    } catch {
      // Ignore
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const t = useCallback(
    (key: TranslationKey): string => DICTIONARY[locale][key],
    [locale],
  );

  const value = useMemo<I18nContextValue>(
    () => ({ locale, setLocale, t }),
    [locale, setLocale, t],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useI18n must be used inside I18nProvider.");
  }
  return ctx;
}
