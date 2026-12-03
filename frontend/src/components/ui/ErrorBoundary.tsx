import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/Button";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      message: error instanceof Error ? error.message : "Unexpected UI rendering error.",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("ResearchPilot UI ErrorBoundary caught error:", error, info.componentStack);
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="flex min-h-[60vh] items-center justify-center p-6">
        <div
          role="alert"
          className="max-w-md rounded-xl border border-[var(--status-error-border)] bg-[var(--bg-surface)] p-6 text-center shadow-[var(--shadow-elevated)]"
        >
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-[var(--status-error-bg)] text-[var(--status-error-fg)]">
            <AlertTriangle className="h-5 w-5" aria-hidden="true" />
          </div>
          <h1 className="text-lg font-semibold text-[var(--text-primary)]">
            Something went wrong displaying this view
          </h1>
          <p className="mt-2 text-sm text-[var(--text-secondary)]">{this.state.message}</p>
          <div className="mt-5 flex justify-center gap-2">
            <Button
              variant="outline"
              onClick={() => this.setState({ hasError: false, message: "" })}
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Try again
            </Button>
            <Button onClick={() => window.location.assign("/")}>Go to Research Home</Button>
          </div>
        </div>
      </div>
    );
  }
}
