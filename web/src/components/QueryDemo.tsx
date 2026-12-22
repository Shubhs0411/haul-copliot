"use client";

import { useState } from "react";
import {
  ApiError,
  HitlResult,
  decideHumanReview,
  runComplianceQuery,
  startHumanReviewQuery,
} from "@/lib/api";
import { RiskBadge } from "./RiskBadge";

const EXAMPLES = [
  "Should we approve DOT 2345678 for hazmat today?",
  "Run a full safety check on DOT 2345678",
  "Check driver qualification status for CDL license D1234567",
  "What is the CSA intervention threshold for unsafe driving?",
];

type View = {
  status: "completed" | "waiting_for_human" | "rejected";
  response: string;
  riskLevel: string;
  route?: string | null;
  intent?: string | null;
  traceId?: string | null;
  latencyMs: number;
  timeline?: Array<{ node?: string; [key: string]: unknown }>;
  threadId?: string;
  reason?: string;
  reviewer?: string | null;
  reviewMode: boolean;
};

function errorText(err: unknown): string {
  if (!(err instanceof ApiError)) {
    return "Could not reach the Haul Copilot API. Is the backend running and NEXT_PUBLIC_API_URL set?";
  }
  let detail = err.message;
  try {
    detail = JSON.parse(err.message).detail ?? detail;
  } catch {
    /* plain-text body */
  }
  if (err.status === 401) return `Not authorized (401): ${detail}`;
  if (err.status === 403) return `Refused (403): ${detail}. Only reviewer keys can approve.`;
  if (err.status === 409) return `Nothing to decide (409): ${detail}. It may already be decided, or the server restarted.`;
  return `API error (${err.status}): ${String(detail).slice(0, 300)}`;
}

function fromHitl(res: HitlResult, latencyMs: number): View {
  const meta = (res.metadata ?? {}) as Record<string, unknown>;
  const review = meta.human_review as { approved?: boolean; decision_payload?: { reviewer?: string } } | undefined;
  if (res.status === "waiting_for_human") {
    const gate = res.interrupts?.[0]?.value ?? {};
    return {
      status: "waiting_for_human",
      response: gate.draft_recommendation ?? "",
      riskLevel: res.risk_level ?? "unknown",
      route: gate.agent ?? null,
      intent: res.intent ?? gate.intent ?? null,
      traceId: gate.trace_id ?? null,
      latencyMs,
      threadId: res.thread_id,
      reason: gate.reason,
      reviewMode: true,
    };
  }
  return {
    status: review && review.approved === false ? "rejected" : "completed",
    response: res.response ?? "",
    riskLevel: res.risk_level ?? "unknown",
    route: (meta.agent as string) ?? null,
    intent: res.intent ?? null,
    traceId: (meta.trace as string) ?? null,
    latencyMs,
    threadId: res.thread_id,
    reviewer: review?.decision_payload?.reviewer ?? null,
    reviewMode: true,
  };
}

export function QueryDemo() {
  const [query, setQuery] = useState(EXAMPLES[0]);
  const [reviewMode, setReviewMode] = useState(true);
  const [loading, setLoading] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [reviewerKey, setReviewerKey] = useState("");
  const [reviewerNote, setReviewerNote] = useState("");

  async function submit(q: string) {
    if (!q.trim() || loading) return;
    setLoading(true);
    setError(null);
    setView(null);
    const t0 = performance.now();
    try {
      if (reviewMode) {
        const res = await startHumanReviewQuery(q.trim());
        setView(fromHitl(res, performance.now() - t0));
      } else {
        const res = await runComplianceQuery(q.trim());
        setView({
          status: "completed",
          response: res.response,
          riskLevel: res.risk_level ?? "unknown",
          route: res.route,
          intent: res.intent,
          traceId: res.trace_id,
          latencyMs: res.latency_ms,
          timeline: res.timeline,
          reviewMode: false,
        });
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  async function decide(approved: boolean) {
    if (!view?.threadId || deciding) return;
    setDeciding(true);
    setError(null);
    const t0 = performance.now();
    try {
      const res = await decideHumanReview(view.threadId, approved, reviewerKey.trim(), reviewerNote.trim());
      setView(fromHitl(res, performance.now() - t0));
    } catch (err) {
      setError(errorText(err)); // keep the held draft on screen so the reviewer can retry
    } finally {
      setDeciding(false);
    }
  }

  const border = { borderColor: "var(--border-hairline)" };

  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <div className="lg:col-span-2">
        <label className="mb-2 block text-sm font-medium">Compliance query</label>
        <textarea
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          rows={4}
          className="w-full rounded-lg border p-3 text-sm outline-none focus:ring-2"
          style={{ ...border, background: "var(--surface-1)", color: "var(--ink-primary)" }}
          placeholder="Ask about a carrier, driver, or regulation..."
        />

        <div className="mt-3 flex flex-wrap gap-2">
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              onClick={() => setQuery(ex)}
              className="rounded-full border px-3 py-1 text-xs transition-colors hover:bg-[var(--surface-2)]"
              style={{ ...border, color: "var(--ink-secondary)" }}
            >
              {ex.length > 42 ? ex.slice(0, 42) + "…" : ex}
            </button>
          ))}
        </div>

        <label className="mt-4 flex cursor-pointer items-start gap-2 text-xs" style={{ color: "var(--ink-secondary)" }}>
          <input
            type="checkbox"
            checked={reviewMode}
            onChange={(e) => setReviewMode(e.target.checked)}
            className="mt-0.5"
          />
          <span>
            Human review for sensitive decisions. Carrier vetting and driver qualification answers are held until a
            reviewer approves them.
          </span>
        </label>

        <button
          onClick={() => submit(query)}
          disabled={loading}
          className="mt-4 w-full rounded-lg py-2.5 text-sm font-semibold text-white shadow-sm transition-opacity disabled:opacity-60 sm:w-auto sm:px-6"
          style={{ background: "var(--brand-blue)" }}
        >
          {loading ? "Routing query…" : "Run query"}
        </button>
      </div>

      <div className="lg:col-span-3">
        <div className="min-h-[280px] rounded-xl border p-5" style={{ ...border, background: "var(--surface-1)" }}>
          {!view && !error && !loading && (
            <p className="text-sm" style={{ color: "var(--ink-muted)" }}>
              Results appear here, with the routed specialist, risk level, latency and citations.
            </p>
          )}
          {loading && (
            <div className="flex items-center gap-2 text-sm" style={{ color: "var(--ink-secondary)" }}>
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />
              {reviewMode ? "Router → specialist → approval gate…" : "Router → specialist → synthesizer…"}
            </div>
          )}
          {error && (
            <div className="mb-4 text-sm" style={{ color: "var(--status-critical)" }}>
              {error}
            </div>
          )}
          {view && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2 text-xs" style={{ color: "var(--ink-muted)" }}>
                <RiskBadge value={view.riskLevel} />
                {view.status === "waiting_for_human" && (
                  <span
                    className="rounded-full px-2.5 py-1 font-medium"
                    style={{ background: "rgba(201,133,0,0.14)", color: "var(--status-warning)" }}
                  >
                    Held for human review
                  </span>
                )}
                {view.status === "completed" && view.reviewMode && view.reviewer && (
                  <span
                    className="rounded-full px-2.5 py-1 font-medium"
                    style={{ background: "rgba(12,163,12,0.12)", color: "var(--status-good)" }}
                  >
                    Approved by {view.reviewer}
                  </span>
                )}
                {view.status === "rejected" && (
                  <span
                    className="rounded-full px-2.5 py-1 font-medium"
                    style={{ background: "rgba(208,59,59,0.14)", color: "var(--status-critical)" }}
                  >
                    Rejected by reviewer
                  </span>
                )}
                {(view.route || view.intent) && (
                  <span className="rounded-full border px-2.5 py-1" style={border}>
                    route: {view.route ?? view.intent}
                  </span>
                )}
                <span className="rounded-full border px-2.5 py-1 tabular-nums" style={border}>
                  {view.latencyMs.toFixed(0)} ms
                </span>
                {view.traceId && (
                  <span className="rounded-full border px-2.5 py-1 font-mono" style={border}>
                    {view.traceId.slice(0, 8)}
                  </span>
                )}
              </div>

              {view.status === "waiting_for_human" && (
                <div
                  className="space-y-3 rounded-lg border p-4"
                  style={{ borderColor: "var(--status-warning)", background: "var(--surface-2)" }}
                >
                  <p className="text-xs" style={{ color: "var(--ink-secondary)" }}>
                    {view.reason ?? "This recommendation needs human approval before release."} Draft below. Nothing
                    is released until a reviewer decides.
                  </p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      type="password"
                      autoComplete="off"
                      value={reviewerKey}
                      onChange={(e) => setReviewerKey(e.target.value)}
                      placeholder="Reviewer API key"
                      className="rounded-md border px-3 py-2 text-sm outline-none"
                      style={{ ...border, background: "var(--surface-1)", color: "var(--ink-primary)" }}
                    />
                    <input
                      value={reviewerNote}
                      onChange={(e) => setReviewerNote(e.target.value)}
                      placeholder="Reviewer note (optional)"
                      className="rounded-md border px-3 py-2 text-sm outline-none"
                      style={{ ...border, background: "var(--surface-1)", color: "var(--ink-primary)" }}
                    />
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => decide(true)}
                      disabled={deciding}
                      className="rounded-md px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
                      style={{ background: "var(--status-good)" }}
                    >
                      {deciding ? "Sending…" : "Approve & release"}
                    </button>
                    <button
                      onClick={() => decide(false)}
                      disabled={deciding}
                      className="rounded-md border px-4 py-2 text-sm font-semibold disabled:opacity-60"
                      style={{ borderColor: "var(--status-critical)", color: "var(--status-critical)" }}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              )}

              <p className="whitespace-pre-wrap text-sm leading-relaxed">{view.response}</p>

              {view.timeline && view.timeline.length > 0 && (
                <div className="border-t pt-3" style={border}>
                  <div className="mb-2 text-xs font-medium" style={{ color: "var(--ink-muted)" }}>
                    Orchestration timeline
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {view.timeline.map((step, i) => (
                      <span
                        key={i}
                        className="rounded-md px-2 py-1 text-[11px]"
                        style={{ background: "var(--surface-2)", color: "var(--ink-secondary)" }}
                      >
                        {String(step.node ?? JSON.stringify(step))}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
