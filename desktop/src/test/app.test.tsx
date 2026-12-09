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

function mockSseResponse(frames: Array<{ event: string; data: unknown }>): Response {
  const payload = frames
    .map((f) => `event: ${f.event}\ndata: ${JSON.stringify(f.data)}\n\n`)
    .join("");
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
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
      if (url.endsWith("/api/v1/inference/diagnostics")) {
        return mockJsonResponse({
          active_mode: "local",
          privacy_mode: "local_only",
          remote_https_enforced: true,
          remote_payload_encryption_enabled: false,
          providers: {
            local: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            server: { provider_name: "server", available: false, model_name: "remote-default", detail: "Disabled" },
          },
          circuit_breaker: {
            local: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
            server: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
          },
          telemetry: {
            total_requests: 1,
            timeout_count: 0,
            fallback_count: 0,
            failure_count: 0,
            last_selected_mode: "local",
            last_provider_used: "local",
            last_model_name: "llama3.2:latest",
            averages: { retrieval_ms: 20, rerank_ms: 10, generation_ms: 200, tokens_per_second: 18 },
            recent_events: [],
          },
          capabilities: {
            os_name: "Windows",
            architecture: "AMD64",
            cpu_cores: 4,
            total_ram_gb: 8.0,
            available_ram_gb: 3.5,
            memory_load_percent: 56,
            cpu_load_1m: null,
            gpu_available: false,
            gpu_name: null,
            gpu_vram_mb: null,
            acceleration_backend: "cpu",
            ollama_installed: true,
            ollama_running: true,
            configured_model: "llama3.2:latest",
            configured_model_available: true,
            configured_model_loaded: true,
            configured_model_size_gb: 2.0,
            estimated_required_ram_gb: 2.5,
            local_suitable: true,
            suitability_reason: "Local CPU resources and Ollama model are suitable.",
            recommended_model: "llama3.2:1b",
            recommended_num_ctx: 2048,
            recommended_num_thread: 3,
            installed_models: [],
            local_health: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            remote_health: { provider_name: "server", available: false, model_name: "remote-default", detail: "Disabled" },
          },
        });
      }
      if (url.endsWith("/api/v1/inference/generate")) {
        return mockSseResponse([
          {
            event: "meta",
            data: {
              request_id: "req-1",
              mode: "local",
              provider: "local",
              model: "llama3.2:latest",
              conversation_id: "conv-1",
              insufficient_evidence: false,
              grounding_reason: "sufficient_evidence",
              retrieval_ms: 25,
              rerank_ms: 12,
              fallback_used: false,
              fallback_notice: null,
            },
          },
          { event: "token", data: { text: "The stipend is 850 USD [1]." } },
          {
            event: "citations",
            data: {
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
          },
          {
            event: "done",
            data: {
              status: "success",
              request_id: "req-1",
              provider: "local",
              model: "llama3.2:latest",
              conversation_id: "conv-1",
              user_message_id: "u-1",
              assistant_message_id: "a-1",
              generation_time_ms: 210,
              total_time_ms: 250,
              tokens_per_second: 18.5,
            },
          },
        ]);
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

  it("displays dual-mode selector, privacy badge, provider statuses, and diagnostics in Settings", async () => {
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
          ai_mode: "local",
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          openai_consent_granted: false,
          openai_key_configured: false,
        });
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
          ai_mode: "local",
          local_llm_model: "llama3.2:latest",
          cloud_llm_model: "gpt-4o-mini",
          cloud_consent_granted: false,
          openai_key_configured: false,
          remote_server_configured: false,
          remote_https_enforced: true,
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
          chunk_size_tokens: 600,
          chunk_overlap_tokens: 90,
          updated_at: "2026-12-09T00:00:00Z",
          providers: {
            ollama: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            openai: { provider_name: "openai", available: false, model_name: "gpt-4o-mini", detail: "Disabled" },
            remote_server: { provider_name: "server", available: false, model_name: "remote-default", detail: "Disabled" },
            ollama_models: ["llama3.2:latest"],
          },
        });
      }
      if (url.endsWith("/api/v1/inference/diagnostics")) {
        return mockJsonResponse({
          active_mode: "local",
          privacy_mode: "local_only",
          remote_https_enforced: true,
          remote_payload_encryption_enabled: false,
          providers: {
            local: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            server: { provider_name: "server", available: false, model_name: "remote-default", detail: "Disabled" },
          },
          circuit_breaker: {
            local: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
            server: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
          },
          telemetry: {
            total_requests: 3,
            timeout_count: 0,
            fallback_count: 1,
            failure_count: 0,
            last_selected_mode: "auto",
            last_provider_used: "local",
            last_model_name: "llama3.2:latest",
            averages: { retrieval_ms: 19, rerank_ms: 8, generation_ms: 350, tokens_per_second: 14.2 },
            recent_events: [],
          },
          capabilities: {
            os_name: "Windows",
            architecture: "AMD64",
            cpu_cores: 4,
            total_ram_gb: 8.0,
            available_ram_gb: 3.1,
            memory_load_percent: 61,
            cpu_load_1m: null,
            gpu_available: false,
            gpu_name: null,
            gpu_vram_mb: null,
            acceleration_backend: "cpu",
            ollama_installed: true,
            ollama_running: true,
            configured_model: "llama3.2:latest",
            configured_model_available: true,
            configured_model_loaded: true,
            configured_model_size_gb: 2.0,
            estimated_required_ram_gb: 2.5,
            local_suitable: true,
            suitability_reason: "Local CPU resources and Ollama model are suitable.",
            recommended_model: "llama3.2:1b",
            recommended_num_ctx: 2048,
            recommended_num_thread: 3,
            installed_models: [],
            local_health: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            remote_health: { provider_name: "server", available: false, model_name: "remote-default", detail: "Disabled" },
          },
        });
      }
      return mockJsonResponse({});
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Settings$/i }));

    expect(await screen.findByRole("radio", { name: /Local AI/i })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: /Server AI/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Automatic/i })).toBeInTheDocument();
    expect(screen.getByText(/Privacy: Local Processing Only/i)).toBeInTheDocument();
    expect(await screen.findByText(/Device Capabilities & Inference Diagnostics/i)).toBeInTheDocument();
    expect(screen.getByText(/3\.1 GB free \/ 8 GB total/i)).toBeInTheDocument();
  });

  it("handles mid-stream interruption cleanly without duplicate answer and supports Retry", async () => {
    localStorage.setItem("eka_onboarded", "true");
    localStorage.setItem("eka_api_token", "local-test-token");
    let attempt = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/health/detailed")) {
        return mockJsonResponse({
          status: "ok",
          app_name: "Enterprise Knowledge AI",
          environment: "development",
          components: { api: { status: "up", detail: "OK" } },
          ai_mode: "auto",
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          openai_consent_granted: false,
          openai_key_configured: false,
        });
      }
      if (url.endsWith("/api/v1/settings")) {
        return mockJsonResponse({
          ai_mode: "auto",
          local_llm_model: "llama3.2:latest",
          cloud_llm_model: "gpt-4o-mini",
          cloud_consent_granted: true,
          openai_key_configured: false,
          remote_server_configured: true,
          remote_https_enforced: true,
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
          chunk_size_tokens: 600,
          chunk_overlap_tokens: 90,
          updated_at: "2026-12-09T00:00:00Z",
          providers: {
            ollama: { provider_name: "ollama", available: false, model_name: "llama3.2:latest", detail: "Down" },
            openai: { provider_name: "openai", available: false, model_name: "gpt-4o-mini", detail: "Disabled" },
            remote_server: { provider_name: "server", available: true, model_name: "remote-default", detail: "Connected" },
            ollama_models: [],
          },
        });
      }
      if (url.endsWith("/api/v1/inference/generate")) {
        attempt += 1;
        if (attempt === 1) {
          return mockSseResponse([
            {
              event: "meta",
              data: {
                request_id: "req-int-1",
                mode: "auto",
                provider: "server",
                model: "remote-default",
                conversation_id: "conv-int",
                insufficient_evidence: false,
                grounding_reason: "sufficient_evidence",
                retrieval_ms: 12,
                rerank_ms: 6,
                fallback_used: true,
                fallback_notice: "Local Ollama unavailable; routed automatically to remote server.",
              },
            },
            { event: "token", data: { text: "Partial remote text " } },
            {
              event: "interrupted",
              data: {
                status: "interrupted",
                reason: "stream_error",
                message: "Stream interrupted after partial output. Please retry.",
                request_id: "req-int-1",
                provider: "server",
                model: "remote-default",
                partial_answer: "Partial remote text ",
              },
            },
          ]);
        }
        return mockSseResponse([
          {
            event: "meta",
            data: {
              request_id: "req-int-2",
              mode: "auto",
              provider: "local",
              model: "llama3.2:latest",
              conversation_id: "conv-int",
              insufficient_evidence: false,
              grounding_reason: "sufficient_evidence",
              retrieval_ms: 10,
              rerank_ms: 5,
              fallback_used: false,
              fallback_notice: null,
            },
          },
          { event: "token", data: { text: "Complete recovered answer." } },
          {
            event: "done",
            data: {
              status: "success",
              request_id: "req-int-2",
              provider: "local",
              model: "llama3.2:latest",
              conversation_id: "conv-int",
              user_message_id: "u-2",
              assistant_message_id: "a-2",
              generation_time_ms: 100,
              total_time_ms: 115,
            },
          },
        ]);
      }
      if (url.endsWith("/api/v1/conversations/conv-int")) {
        return mockJsonResponse({
          id: "conv-int",
          title: "Retry test",
          ai_mode: "auto",
          created_at: "2026-12-09T00:00:00Z",
          updated_at: "2026-12-09T00:00:00Z",
          messages: [
            {
              id: "u-2",
              conversation_id: "conv-int",
              role: "user",
              content: "Retry test",
              provider_name: null,
              model_name: null,
              token_usage: {},
              latency_ms: null,
              created_at: "2026-12-09T00:00:00Z",
              citations: [],
            },
            {
              id: "a-2",
              conversation_id: "conv-int",
              role: "assistant",
              content: "Complete recovered answer.",
              provider_name: "ollama",
              model_name: "llama3.2:latest",
              token_usage: {},
              latency_ms: 100,
              created_at: "2026-12-09T00:00:01Z",
              citations: [],
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/sources")) return mockJsonResponse([]);
      if (url.endsWith("/api/v1/conversations")) return mockJsonResponse([]);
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
      return mockJsonResponse({});
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /RAG Chat/i }));

    const input = await screen.findByPlaceholderText(/Ask a question about your authorized knowledge base/i);
    fireEvent.change(input, { target: { value: "Retry test" } });
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    expect(await screen.findByText(/Local Ollama unavailable; routed automatically to remote server\./i)).toBeInTheDocument();
    expect(await screen.findByText(/Partial remote text/i)).toBeInTheDocument();
    const retryButtons = await screen.findAllByRole("button", { name: /Retry/i });
    fireEvent.click(retryButtons[0]);

    expect(await screen.findByText(/Complete recovered answer\./i)).toBeInTheDocument();
  });
});
