import { NavLink } from "react-router-dom";
import {
  Activity,
  BarChart3,
  BookOpen,
  FileSearch,
  FileText,
  Scale,
} from "lucide-react";
import { cn } from "@/lib/cn";
import { useI18n } from "@/lib/i18n";

export function ExecutionSubNav({ executionId }: { executionId: string }) {
  const { locale } = useI18n();

  const tabs = [
    {
      to: `/research/${executionId}`,
      end: true,
      label: locale === "hi" ? "कार्यक्षेत्र" : "Workspace",
      icon: Activity,
    },
    {
      to: `/research/${executionId}/results`,
      end: false,
      label: locale === "hi" ? "परिणाम" : "Results",
      icon: BarChart3,
    },
    {
      to: `/research/${executionId}/report`,
      end: false,
      label: locale === "hi" ? "रिपोर्ट" : "Report",
      icon: FileText,
    },
    {
      to: `/research/${executionId}/sources`,
      end: false,
      label: locale === "hi" ? "स्रोत" : "Sources",
      icon: BookOpen,
    },
    {
      to: `/research/${executionId}/evidence`,
      end: false,
      label: locale === "hi" ? "साक्ष्य" : "Evidence",
      icon: FileSearch,
    },
    {
      to: `/research/${executionId}/claims`,
      end: false,
      label: locale === "hi" ? "दावे और विरोधाभास" : "Claims & Conflicts",
      icon: Scale,
    },
  ];

  return (
    <nav
      aria-label="Execution views"
      className="no-print mb-6 flex items-center gap-1 overflow-x-auto border-b border-[var(--border-subtle)] pb-2"
    >
      {tabs.map((tab) => {
        const Icon = tab.icon;
        return (
          <NavLink
            key={tab.to}
            to={tab.to}
            end={tab.end}
            className={({ isActive }) =>
              cn(
                "inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors whitespace-nowrap",
                isActive
                  ? "bg-[var(--accent-soft)] text-[var(--accent-text)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]",
              )
            }
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{tab.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );
}
