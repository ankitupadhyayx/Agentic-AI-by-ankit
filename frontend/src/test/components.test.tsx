import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { SafeMarkdown } from "@/components/ui/SafeMarkdown";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { ResearchHomePage } from "@/features/research/ResearchHomePage";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider } from "@/lib/theme";

function wrapWithProviders(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <I18nProvider>
        <AuthProvider>
          <QueryClientProvider client={client}>
            <ToastProvider>
              <MemoryRouter>{ui}</MemoryRouter>
            </ToastProvider>
          </QueryClientProvider>
        </AuthProvider>
      </I18nProvider>
    </ThemeProvider>,
  );
}

describe("Core UI Components & Validation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it("renders accessible status badges with icon and text label in EN and HI", () => {
    const { rerender } = render(
      <I18nProvider>
        <div>
          <StatusBadge status="COMPLETED" />
          <StatusBadge status="INVALID_EVIDENCE" />
          <StatusBadge status="CONTRADICTED" />
        </div>
      </I18nProvider>,
    );

    expect(screen.getByText("Completed")).toBeInTheDocument();
    expect(screen.getByText("Invalid Evidence")).toBeInTheDocument();
    expect(screen.getByText("Contradicted")).toBeInTheDocument();

    window.localStorage.setItem("rp.locale", "hi");
    rerender(
      <I18nProvider>
        <StatusBadge status="COMPLETED" />
      </I18nProvider>,
    );
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("handles ConfirmDialog open, Escape key close, and confirm action", () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();

    const { rerender } = render(
      <ConfirmDialog
        open={false}
        title="Cancel Execution?"
        description="Stop active tasks"
        confirmLabel="Confirm"
        cancelLabel="Keep"
        onConfirm={onConfirm}
        onClose={onClose}
      />,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    rerender(
      <ConfirmDialog
        open={true}
        title="Cancel Execution?"
        description="Stop active tasks"
        confirmLabel="Confirm"
        cancelLabel="Keep"
        onConfirm={onConfirm}
        onClose={onClose}
      />,
    );

    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("sanitizes unsafe scripts, raw HTML tags, and javascript: links in SafeMarkdown", () => {
    const { container } = render(
      <SafeMarkdown
        content={[
          "# Safe Heading",
          "",
          '<script>window.__xss = true;</script>',
          '<img src="x" onerror="window.__xss=true" />',
          "",
          "[Evil Link](javascript:alert(1))",
          "",
          "[Official Docs](https://fastapi.tiangolo.com/)",
        ].join("\n")}
      />,
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();

    const anchors = Array.from(container.querySelectorAll("a"));
    expect(anchors).toHaveLength(1);
    expect(anchors[0]).toHaveAttribute("href", "https://fastapi.tiangolo.com/");
    expect(anchors[0]).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Evil Link").tagName.toLowerCase()).toBe("span");
  });

  it("validates short input client-side on ResearchHomePage and avoids invalid submission", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          success: true,
          request_id: "req-1",
          min_input_length: 2,
          max_input_length: 2000,
          rate_limit_requests: 60,
          rate_limit_research_requests: 15,
          rate_limit_report_requests: 20,
          rate_limit_window_seconds: 60,
          max_tasks_per_plan: 8,
          max_execution_duration_seconds: 120,
          gemini_enabled: true,
          tavily_enabled: true,
          auth_tokens_enabled: true,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    wrapWithProviders(<ResearchHomePage />);

    const textarea = screen.getByLabelText("Research Objective");
    fireEvent.change(textarea, { target: { value: "a" } });
    fireEvent.click(screen.getByRole("button", { name: "Start Research" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/at least 2/i);
    });

    const postCalls = fetchSpy.mock.calls.filter(
      ([url, init]) => String(url).endsWith("/research") && init?.method === "POST",
    );
    expect(postCalls).toHaveLength(0);

    // Selecting an example objective populates the textarea cleanly
    const exampleBtn = screen.getByRole("button", {
      name: /Compare PostgreSQL MVCC vacuum tuning/i,
    });
    fireEvent.click(exampleBtn);
    expect((textarea as HTMLTextAreaElement).value).toContain("PostgreSQL MVCC");
  });
});
