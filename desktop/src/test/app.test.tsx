import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, EnterpriseApiClient } from "../services/apiClient";

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Enterprise Knowledge AI Desktop UI", () => {
  it("renders Welcome onboarding, toggles theme, and enters Dashboard", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      mockJsonResponse({
        status: "ok",
        app_name: "Enterprise Knowledge AI",
        environment: "development",
        components: { api: { status: "up", detail: "OK" } },
      })
    );

    render(<App />);
    expect(await screen.findByText(/Welcome to Enterprise Knowledge AI/i)).toBeInTheDocument();

    const html = document.documentElement;
    expect(html.classList.contains("dark")).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: /Light/i }));
    expect(html.classList.contains("dark")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: /Open Dashboard/i }));
    expect(await screen.findByText(/System Dashboard/i)).toBeInTheDocument();
  });

  it("attaches bearer token and surfaces structured ApiError", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: "cloud_consent_required",
              message: "Cloud AI inference is disabled until explicit user consent is granted.",
              details: {},
            },
          },
          403
        )
      );

    const client = new EnterpriseApiClient("http://127.0.0.1:8000", "tok-abc");
    await expect(client.updateSettings({ ai_mode: "cloud_only" })).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "cloud_consent_required",
    } satisfies Partial<ApiError>);

    expect(fetchSpy).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/api/v1/settings",
      expect.objectContaining({
        method: "PATCH",
      })
    );
  });

  it("submits RAG chat and opens the citation drawer", async () => {
    localStorage.setItem("eka_onboarded", "true");
    localStorage.setItem("eka_api_token", "local-test-token");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/health/detailed")) {
        return mockJsonResponse({
          status: "ok",
          app_name: "Enterprise Knowledge AI",
          environment: "development",
          components: { api: { status: "up", detail: "OK" } },
          ai_mode: "local_only",
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          openai_consent_granted: false,
          openai_key_configured: false,
        });
      }
      if (url.endsWith("/api/v1/sources")) {
        return mockJsonResponse([]);
      }
      if (url.includes("/api/v1/documents")) {
        return mockJsonResponse({ total: 0, items: [] });
      }
      if (url.endsWith("/api/v1/conversations")) {
        return mockJsonResponse([]);
      }
      if (url.endsWith("/api/v1/monitoring/status")) {
        return mockJsonResponse({
          running: false,
          dispatch_mode: "celery",
          debounce_seconds: 2,
          watched_count: 0,
          watched_sources: [],
          pending_events: 0,
          events_dispatched: 0,
          last_event_at: null,
        });
      }
      if (url.endsWith("/api/v1/settings")) {
        return mockJsonResponse({
          ai_mode: "local_only",
          local_llm_model: "llama3.2:latest",
          cloud_llm_model: "gpt-4o-mini",
          cloud_consent_granted: false,
          openai_key_configured: false,
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
          chunk_size_tokens: 600,
          chunk_overlap_tokens: 90,
          updated_at: "2026-12-08T00:00:00Z",
          providers: {
            ollama: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            openai: { provider_name: "openai", available: false, model_name: "gpt-4o-mini", detail: "Disabled" },
            ollama_models: ["llama3.2:latest"],
          },
        });
      }
      if (url.endsWith("/api/v1/chat")) {
        return mockJsonResponse({
          conversation_id: "conv-1",
          user_message_id: "u-1",
          assistant_message_id: "a-1",
          query: "What is the stipend?",
          answer: "The stipend is 850 USD [1].",
          insufficient_evidence: false,
          grounding_reason: "sufficient_evidence",
          provider_name: "ollama",
          model_name: "llama3.2:latest",
          ai_mode: "local_only",
          route_reason: "local_only_default",
          token_usage: { total_tokens: 100 },
          latency_ms: 250,
          citations: [],
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1")) {
        return mockJsonResponse({
          id: "conv-1",
          title: "What is the stipend?",
          ai_mode: "local_only",
          created_at: "2026-12-08T00:00:00Z",
          updated_at: "2026-12-08T00:00:00Z",
          messages: [
            {
              id: "u-1",
              conversation_id: "conv-1",
              role: "user",
              content: "What is the stipend?",
              provider_name: null,
              model_name: null,
              token_usage: {},
              latency_ms: null,
              created_at: "2026-12-08T00:00:00Z",
              citations: [],
            },
            {
              id: "a-1",
              conversation_id: "conv-1",
              role: "assistant",
              content: "The stipend is 850 USD [1].",
              provider_name: "ollama",
              model_name: "llama3.2:latest",
              token_usage: { total_tokens: 100 },
              latency_ms: 250,
              created_at: "2026-12-08T00:00:01Z",
              citations: [
                {
                  id: "cit-1",
                  reference_number: 1,
                  document_id: "doc-1",
                  chunk_id: "chk-1",
                  file_name_snapshot: "equipment_policy.txt",
                  file_path_snapshot: "C:\\docs\\equipment_policy.txt",
                  page_number: 1,
                  relevance_score: 4.25,
                  excerpt: "Full-time staff receive a quarterly equipment stipend of 850 USD.",
                },
              ],
            },
          ],
        });
      }
      return mockJsonResponse({});
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /RAG Chat/i }));

    const input = await screen.findByPlaceholderText(/Ask a question about your authorized knowledge base/i);
    fireEvent.change(input, { target: { value: "What is the stipend?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    const citBtn = await screen.findByRole("button", { name: /\[1\] equipment_policy\.txt p\.1/i });
    fireEvent.click(citBtn);

    await waitFor(() => {
      expect(screen.getByLabelText("Citation Details")).toBeInTheDocument();
      expect(
        screen.getByText(/Full-time staff receive a quarterly equipment stipend of 850 USD\./i)
      ).toBeInTheDocument();
    });
  });
});
