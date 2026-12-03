import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { sanitizeExternalUrl } from "@/lib/format";

/**
 * Renders backend-generated Markdown safely:
 * - Raw HTML tags inside Markdown are skipped (`skipHtml`) with no `dangerouslySetInnerHTML`.
 * - Links are validated against strict http/https allowlist with noopener/noreferrer.
 */
export function SafeMarkdown({ content }: { content: string }) {
  return (
    <div className="space-y-3 text-sm leading-relaxed text-[var(--text-secondary)]">
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h2 className="mt-5 text-xl font-bold text-[var(--text-primary)]">{children}</h2>
          ),
          h2: ({ children }) => (
            <h3 className="mt-4 text-lg font-semibold text-[var(--text-primary)]">{children}</h3>
          ),
          h3: ({ children }) => (
            <h4 className="mt-3 text-base font-semibold text-[var(--text-primary)]">{children}</h4>
          ),
          p: ({ children }) => <p className="leading-7">{children}</p>,
          ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-[var(--accent)] bg-[var(--bg-elevated)] px-4 py-2 text-[var(--text-secondary)]">
              {children}
            </blockquote>
          ),
          code: ({ children }) => (
            <code className="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-xs text-[var(--text-primary)]">
              {children}
            </code>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto rounded-lg border border-[var(--border-subtle)]">
              <table className="w-full border-collapse text-left text-xs">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 font-semibold text-[var(--text-primary)]">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="border-b border-[var(--border-subtle)] px-3 py-2">{children}</td>
          ),
          a: ({ href, children }) => {
            const safeHref = sanitizeExternalUrl(href);
            if (!safeHref) {
              return <span className="underline decoration-dotted">{children}</span>;
            }
            return (
              <a
                href={safeHref}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-[var(--accent-text)] underline underline-offset-2 hover:opacity-80"
              >
                {children}
              </a>
            );
          },
        }}
      >
        {content}
      </Markdown>
    </div>
  );
}
