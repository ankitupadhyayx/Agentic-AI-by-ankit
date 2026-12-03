import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { LanguageSwitcher, ThemeSwitcher } from "@/components/layout/ThemeLanguageControls";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider, resolveThemeForDate } from "@/lib/theme";

function renderControls(initialPath = "/") {
  return render(
    <ThemeProvider>
      <I18nProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <AppShell>
              <div>
                <ThemeSwitcher />
                <LanguageSwitcher />
              </div>
            </AppShell>
          </MemoryRouter>
        </AuthProvider>
      </I18nProvider>
    </ThemeProvider>,
  );
}

describe("Theme time-based resolution (Sun 6 AM - 6 PM / Moon 6 PM - 6 AM)", () => {
  it("resolves explicit light and dark modes regardless of clock hour", () => {
    expect(resolveThemeForDate("light", new Date("2026-06-01T23:30:00"))).toBe("light");
    expect(resolveThemeForDate("dark", new Date("2026-06-01T11:00:00"))).toBe("dark");
  });

  it("resolves auto mode to light between 06:00 and 17:59 and dark otherwise", () => {
    expect(resolveThemeForDate("auto", new Date("2026-06-01T05:59:00"))).toBe("dark");
    expect(resolveThemeForDate("auto", new Date("2026-06-01T06:00:00"))).toBe("light");
    expect(resolveThemeForDate("auto", new Date("2026-06-01T12:15:00"))).toBe("light");
    expect(resolveThemeForDate("auto", new Date("2026-06-01T17:59:00"))).toBe("light");
    expect(resolveThemeForDate("auto", new Date("2026-06-01T18:00:00"))).toBe("dark");
    expect(resolveThemeForDate("auto", new Date("2026-06-01T00:00:00"))).toBe("dark");
  });
});

describe("ThemeSwitcher, LanguageSwitcher, and WCAG Shell Landmarks", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove("dark");
    document.documentElement.lang = "en";
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("switches between Sun (Light), Moon (Dark), and Auto modes and updates DOM attributes", () => {
    renderControls();

    const moonButtons = screen.getAllByRole("button", { name: "Moon (Dark)" });
    fireEvent.click(moonButtons[0]!);

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme-mode")).toBe("dark");
    expect(window.localStorage.getItem("rp.theme_mode")).toBe("dark");
    expect(moonButtons[0]).toHaveAttribute("aria-pressed", "true");

    const sunButtons = screen.getAllByRole("button", { name: "Sun (Light)" });
    fireEvent.click(sunButtons[0]!);

    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem("rp.theme_mode")).toBe("light");

    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-06-01T19:00:00"));
    const autoButtons = screen.getAllByRole("button", { name: "Auto (6 AM–6 PM)" });
    act(() => {
      fireEvent.click(autoButtons[0]!);
    });
    expect(document.documentElement.getAttribute("data-theme-mode")).toBe("auto");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });

  it("switches language between English and Hindi (हिन्दी) and updates html[lang] and landmark text", () => {
    renderControls();

    expect(document.documentElement.lang).toBe("en");
    expect(screen.getByText("Skip to main content")).toBeInTheDocument();

    const hiButton = screen.getAllByRole("button", { name: "भाषा हिन्दी में बदलें" })[0]!;
    fireEvent.click(hiButton);

    expect(document.documentElement.lang).toBe("hi");
    expect(window.localStorage.getItem("rp.locale")).toBe("hi");
    expect(screen.getByText("मुख्य सामग्री पर जाएँ")).toBeInTheDocument();
    expect(screen.getAllByText("अनुसंधान इतिहास").length).toBeGreaterThan(0);

    const enButton = screen.getAllByRole("button", { name: "Switch language to English" })[0]!;
    fireEvent.click(enButton);
    expect(document.documentElement.lang).toBe("en");
  });

  it("exposes semantic landmarks and keyboard skip link for WCAG 2.2 AA", () => {
    renderControls();
    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    expect(skipLink).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("navigation", { name: "Primary navigation" })).toBeInTheDocument();
  });
});
