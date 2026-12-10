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

    fetchSpy.mockResolvedValueOnce(mockJsonResponse({ detail: "Not Found" }, 404));
    await expect(client.listLiveSearchComparisons()).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      message: expect.stringContaining("/api/v1/search/compare"),
    } satisfies Partial<ApiError>);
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
          cloud_provider: "groq",
          local_llm_model: "llama3.2:latest",
          cloud_llm_model: "openai/gpt-oss-20b",
          cloud_consent_granted: false,
          openai_key_configured: false,
          groq_base_url: "https://api.groq.com/openai/v1",
          groq_model: "openai/gpt-oss-20b",
          groq_enabled: false,
          groq_key_configured: false,
          secret_storage: { available: true, backend_name: "WinVaultKeyring", detail: "OK" },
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
            groq: { provider_name: "groq", available: false, model_name: "openai/gpt-oss-20b", detail: "API key not configured" },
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
    expect(screen.getByRole("radio", { name: /Cloud AI/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Automatic/i })).toBeInTheDocument();
    expect(screen.getByText(/API Key: Not Configured/i)).toBeInTheDocument();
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

  it("completes Groq API key save, test, model fetch, consent, mode switch, removal, and Chat provider badge", async () => {
    localStorage.setItem("eka_onboarded", "true");
    localStorage.setItem("eka_api_token", "local-test-token");

    let keyConfigured = false;
    let consent = false;
    let mode: "local" | "cloud" | "auto" = "local";
    let selectedModel = "llama-3.1-8b-instant";
    let fetchedModelIds: string[] = [];
    let lastTest: { ok: boolean; detail: string; tested_at: string } | null = null;

    const buildSettingsPayload = () => {
      const retired = selectedModel === "llama-3.1-8b-instant";
      const modelAvailable = retired
        ? false
        : fetchedModelIds.length > 0
          ? fetchedModelIds.includes(selectedModel)
          : null;
      return {
        ai_mode: mode,
        cloud_provider: "groq",
        local_llm_model: "llama3.2:latest",
        cloud_llm_model: selectedModel,
        cloud_consent_granted: consent,
        openai_key_configured: false,
        groq_base_url: "https://api.groq.com/openai/v1",
        groq_model: selectedModel,
        groq_enabled: consent && keyConfigured,
        groq_key_configured: keyConfigured,
        groq_model_retired: retired,
        groq_model_available: modelAvailable,
        recommended_groq_model: fetchedModelIds.includes("openai/gpt-oss-20b") ? "openai/gpt-oss-20b" : null,
        available_groq_models: fetchedModelIds,
        secret_storage: { available: true, backend_name: "WinVaultKeyring", detail: "Active" },
        last_cloud_test: lastTest,
        embedding_model: "BAAI/bge-small-en-v1.5",
        embedding_dimension: 384,
        reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
        chunk_size_tokens: 600,
        chunk_overlap_tokens: 90,
        updated_at: "2026-12-10T01:00:00Z",
        providers: {
          ollama: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
          openai: { provider_name: "openai", available: false, model_name: "gpt-4o-mini", detail: "Disabled" },
          groq: {
            provider_name: "groq",
            available: keyConfigured && consent && !retired,
            model_name: selectedModel,
            detail: retired ? "Retired model" : keyConfigured ? "Configured" : "Not configured",
          },
          ollama_models: ["llama3.2:latest"],
        },
      };
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.endsWith("/api/v1/health/detailed")) {
        return mockJsonResponse({
          status: "ok",
          app_name: "Enterprise Knowledge AI",
          environment: "development",
          components: { api: { status: "up", detail: "OK" } },
          ai_mode: mode,
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          openai_consent_granted: consent,
          openai_key_configured: false,
        });
      }
      if (url.endsWith("/api/v1/settings/providers/groq/api-key")) {
        if (method === "PUT") {
          keyConfigured = true;
          return mockJsonResponse({
            configured: true,
            secret_storage: { available: true, backend_name: "WinVaultKeyring", detail: "Active" },
            detail: "Groq API key saved securely in OS Credential Manager.",
          });
        }
        if (method === "DELETE") {
          keyConfigured = false;
          return mockJsonResponse({
            configured: false,
            secret_storage: { available: true, backend_name: "WinVaultKeyring", detail: "Active" },
            detail: "Groq API key removed from OS Credential Manager.",
          });
        }
      }
      if (url.endsWith("/api/v1/settings/providers/groq/test") && method === "POST") {
        lastTest = {
          ok: true,
          detail: "Connected to Groq (2 models available).",
          tested_at: "2026-12-10T01:05:00Z",
        };
        return mockJsonResponse({
          provider: "groq",
          ok: true,
          detail: "Connected to Groq (2 models available).",
          model_count: 2,
          configured_model_available: true,
          tested_at: "2026-12-10T01:05:00Z",
        });
      }
      if (url.endsWith("/api/v1/settings/providers/groq/models")) {
        fetchedModelIds = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"];
        return mockJsonResponse({
          provider: "groq",
          models: [
            { id: "openai/gpt-oss-20b", owned_by: "OpenAI", context_window: 131072 },
            { id: "openai/gpt-oss-120b", owned_by: "OpenAI", context_window: 131072 },
          ],
        });
      }
      if (url.endsWith("/api/v1/settings/providers/groq/reconcile") && method === "POST") {
        fetchedModelIds = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"];
        selectedModel = "openai/gpt-oss-20b";
        return mockJsonResponse(buildSettingsPayload());
      }
      if (url.endsWith("/api/v1/settings")) {
        if (method === "PATCH") {
          const patch = JSON.parse(String(init?.body || "{}")) as Record<string, unknown>;
          if (patch.ai_mode) mode = patch.ai_mode as "local" | "cloud" | "auto";
          if (typeof patch.cloud_consent_granted === "boolean") consent = patch.cloud_consent_granted;
          if (typeof patch.groq_model === "string") selectedModel = patch.groq_model;
        }
        return mockJsonResponse(buildSettingsPayload());
      }
      if (url.endsWith("/api/v1/inference/diagnostics")) {
        return mockJsonResponse({
          active_mode: mode,
          privacy_mode: consent && mode !== "local" ? "remote_permitted" : "local_only",
          remote_https_enforced: true,
          remote_payload_encryption_enabled: false,
          providers: {
            local: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            server: { provider_name: "groq", available: keyConfigured && consent, model_name: selectedModel, detail: "OK" },
          },
          circuit_breaker: {
            local: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
            cloud: { state: "closed", consecutive_failures: 0, cooldown_remaining_seconds: 0, total_trips: 0 },
          },
          telemetry: {
            total_requests: 0,
            timeout_count: 0,
            fallback_count: 0,
            failure_count: 0,
            last_selected_mode: null,
            last_provider_used: null,
            last_model_name: null,
            averages: {},
            recent_events: [],
          },
          capabilities: {
            os_name: "Windows",
            architecture: "AMD64",
            cpu_cores: 4,
            total_ram_gb: 8,
            available_ram_gb: 3,
            memory_load_percent: 62,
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
            configured_model_size_gb: 2,
            estimated_required_ram_gb: 2.5,
            local_suitable: true,
            suitability_reason: "OK",
            recommended_model: "llama3.2:latest",
            recommended_num_ctx: 2048,
            recommended_num_thread: 3,
            installed_models: [],
            local_health: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            remote_health: { provider_name: "groq", available: true, model_name: selectedModel, detail: "OK" },
          },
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
    fireEvent.click(await screen.findByRole("button", { name: /^Settings$/i }));

    // 1. Toggle show/hide & save key
    const keyInput = await screen.findByLabelText(/Groq API Key/i);
    expect(keyInput).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: /Show API key/i }));
    expect(keyInput).toHaveAttribute("type", "text");

    fireEvent.change(keyInput, { target: { value: "gsk_frontend_secret_12345" } });
    fireEvent.click(screen.getByRole("button", { name: /Save API Key/i }));

    expect(await screen.findByText(/API Key: Configured/i)).toBeInTheDocument();
    expect((screen.getByLabelText(/Groq API Key/i) as HTMLInputElement).value).toBe("");

    // Verify retired persisted model triggers warning banner and 1-click switch
    expect(await screen.findByText(/is retired and no longer supported by Groq/i)).toBeInTheDocument();

    // 2. Test connection & fetch models
    fireEvent.click(screen.getByRole("button", { name: /^Test Connection$/i }));
    expect(await screen.findByText(/Connected to Groq \(2 models available\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Fetch Available Models/i }));
    expect(await screen.findByText(/Loaded 2 models from Groq\./i)).toBeInTheDocument();

    const modelSelect = screen.getByLabelText(/Selected Groq Model/i) as HTMLSelectElement;
    expect(modelSelect.value).toBe("openai/gpt-oss-20b");
    fireEvent.change(modelSelect, { target: { value: "openai/gpt-oss-120b" } });
    expect(modelSelect.value).toBe("openai/gpt-oss-120b");
    fireEvent.change(modelSelect, { target: { value: "openai/gpt-oss-20b" } });
    expect(modelSelect.value).toBe("openai/gpt-oss-20b");

    // 3. Switch mode & enable consent
    fireEvent.click(screen.getByRole("radio", { name: /Cloud AI/i }));
    const consentCheckbox = screen.getByLabelText(/Allow Cloud Inference/i);
    fireEvent.click(consentCheckbox);
    fireEvent.click(screen.getByRole("button", { name: /Save AI & Privacy Settings/i }));
    expect(await screen.findByText(/Privacy: Cloud Inference Active When Routed/i)).toBeInTheDocument();

    // 4. Verify Chat displays active Groq Cloud AI provider
    fireEvent.click(screen.getByRole("button", { name: /RAG Chat/i }));
    expect(await screen.findByText(/Groq Cloud AI/i)).toBeInTheDocument();

    // 5. Return to Settings and remove API key cleanly
    fireEvent.click(screen.getByRole("button", { name: /^Settings$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Remove API Key/i }));
    expect(await screen.findByText(/API Key: Not Configured/i)).toBeInTheDocument();
  });

  it("renders Retrieval Evaluation empty state, real benchmark Figures 1-7, query drilldown, and historical compare", async () => {
    localStorage.setItem("eka_onboarded", "true");
    localStorage.setItem("eka_api_token", "local-test-token");

    const run1Id = "11111111-1111-1111-1111-111111111111";
    const run2Id = "22222222-2222-2222-2222-222222222222";
    const dsId = "33333333-3333-3333-3333-333333333333";

    const makeCutoff = (p: number, r: number, f1: number, mrr: number, map: number, ndcg: number, k: number) => ({
      k,
      eligible_queries: 5,
      precision: p,
      recall: r,
      f1,
      mrr,
      map,
      ndcg,
      hit_rate: 1.0,
      success_rate: 1.0,
    });

    const buildCfg = (code: "A" | "B" | "C" | "D", mrr5: number, ndcg5: number, meanMs: number) => ({
      config_code: code,
      name: `Config ${code}`,
      search_mode: code === "A" ? "keyword" : code === "B" ? "semantic" : "hybrid",
      use_reranker: code === "D",
      description: `Config ${code} desc`,
      total_queries: 6,
      eligible_queries: 5,
      unanswerable_queries: 1,
      zero_relevant_queries: 0,
      unanswerable_empty_retrieval_count: 1,
      failed_queries: 0,
      cutoff_metrics: {
        "1": makeCutoff(0.6, 0.3, 0.4, mrr5, mrr5, ndcg5, 1),
        "3": makeCutoff(0.53, 0.6, 0.56, mrr5, mrr5, ndcg5, 3),
        "5": makeCutoff(0.4, 0.8, 0.53, mrr5, mrr5, ndcg5, 5),
        "10": makeCutoff(0.2, 1.0, 0.33, mrr5, mrr5, ndcg5, 10),
      },
      latency: { sample_count: 15, mean_ms: meanMs, median_ms: meanMs - 2, p95_ms: meanMs + 8, min_ms: 4, max_ms: meanMs + 12 },
      category_metrics: {
        exact_keyword: { "5": makeCutoff(0.4, 0.8, 0.53, mrr5, mrr5, ndcg5, 5) },
      },
    });

    const runPayload = (id: string, ndcgD: number) => ({
      id,
      dataset_id: dsId,
      dataset_name: "Eval Set v1",
      dataset_version: 1,
      status: "completed",
      selected_configs: ["A", "B", "C", "D"],
      config_snapshots: {},
      top_k: 10,
      candidate_k: 25,
      rrf_k: 60,
      repetitions: 3,
      warmup_enabled: true,
      warmup_latencies_ms: { A: 20, B: 30, C: 40, D: 120 },
      filters_snapshot: {},
      corpus_snapshot: { indexed_document_count: 4, indexed_chunk_count: 30, embedded_chunk_count: 30 },
      embedding_model: "BAAI/bge-small-en-v1.5",
      embedding_dimension: 384,
      reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
      app_version: "0.1.0",
      database_index_info: {},
      total_queries: 6,
      eligible_queries: 5,
      unanswerable_queries: 1,
      config_summaries: {
        A: buildCfg("A", 0.5, 0.55, 12.4),
        B: buildCfg("B", 0.7, 0.72, 24.1),
        C: buildCfg("C", 0.8, 0.81, 33.8),
        D: buildCfg("D", 0.9, ndcgD, 95.2),
      },
      baseline_deltas: {
        D: [
          {
            baseline_name: "keyword_baseline_A",
            metric_name: "ndcg",
            cutoff_k: 5,
            baseline_value: 0.55,
            candidate_value: ndcgD,
            absolute_diff: ndcgD - 0.55,
            percentage_point_diff: (ndcgD - 0.55) * 100,
            relative_pct_change: ((ndcgD - 0.55) / 0.55) * 100,
          },
        ],
      },
      paired_confidence_intervals: {},
      progress: { run_id: id, status: "completed", total_steps: 24, completed_steps: 24, percent_complete: 100 },
      errors: [],
      notes: null,
      started_at: "2026-12-10T10:00:00Z",
      completed_at: "2026-12-10T10:01:00Z",
    });

    let runsModeEmpty = true;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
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
      if (url.endsWith("/api/v1/sources")) return mockJsonResponse([]);
      if (url.endsWith("/api/v1/conversations")) return mockJsonResponse([]);
      if (url.includes("/api/v1/documents")) return mockJsonResponse({ total: 4, items: [] });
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
          cloud_provider: "groq",
          local_llm_model: "llama3.2:latest",
          cloud_llm_model: "openai/gpt-oss-20b",
          cloud_consent_granted: false,
          openai_key_configured: false,
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_dimension: 384,
          reranker_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
          chunk_size_tokens: 600,
          chunk_overlap_tokens: 90,
          updated_at: "2026-12-10T00:00:00Z",
          providers: {
            ollama: { provider_name: "ollama", available: true, model_name: "llama3.2:latest", detail: "OK" },
            openai: { provider_name: "openai", available: false, model_name: "gpt-4o-mini", detail: "Disabled" },
            ollama_models: ["llama3.2:latest"],
          },
        });
      }
      if (url.endsWith("/api/v1/evaluation/corpus-readiness")) {
        return mockJsonResponse({
          indexed_document_count: 4,
          indexed_chunk_count: 30,
          embedded_chunk_count: 30,
          sufficient_for_evaluation: true,
          warnings: [],
        });
      }
      if (url.endsWith("/api/v1/evaluation/datasets")) {
        return mockJsonResponse([
          {
            id: dsId,
            name: "Eval Set v1",
            description: "HR",
            version: 1,
            query_count: 6,
            verified_query_count: 6,
            created_at: "2026-12-10T09:00:00Z",
            updated_at: "2026-12-10T09:00:00Z",
          },
        ]);
      }
      if (url.endsWith(`/api/v1/evaluation/datasets/${dsId}`)) {
        return mockJsonResponse({
          id: dsId,
          name: "Eval Set v1",
          description: "HR",
          version: 1,
          queries: [],
          validation: {
            dataset_id: dsId,
            dataset_version: 1,
            total_queries: 6,
            verified_queries: 6,
            unverified_queries: 0,
            queries_by_category: { exact_keyword: 6 },
            queries_missing_positive_labels: [],
            ready_for_benchmark: true,
            warnings: [],
          },
          created_at: "2026-12-10T09:00:00Z",
          updated_at: "2026-12-10T09:00:00Z",
        });
      }
      if (url.includes("/api/v1/evaluation/runs?") || url.endsWith("/api/v1/evaluation/runs")) {
        if (method === "POST") {
          runsModeEmpty = false;
          return mockJsonResponse(runPayload(run1Id, 0.91));
        }
        return mockJsonResponse(
          runsModeEmpty
            ? { total: 0, items: [] }
            : {
                total: 2,
                items: [
                  {
                    id: run1Id,
                    dataset_id: dsId,
                    dataset_name: "Eval Set v1",
                    dataset_version: 1,
                    status: "completed",
                    selected_configs: ["A", "B", "C", "D"],
                    top_k: 10,
                    repetitions: 3,
                    total_queries: 6,
                    eligible_queries: 5,
                    unanswerable_queries: 1,
                    started_at: "2026-12-10T10:00:00Z",
                    completed_at: "2026-12-10T10:01:00Z",
                  },
                  {
                    id: run2Id,
                    dataset_id: dsId,
                    dataset_name: "Eval Set v1",
                    dataset_version: 2,
                    status: "completed",
                    selected_configs: ["A", "B", "C", "D"],
                    top_k: 10,
                    repetitions: 3,
                    total_queries: 6,
                    eligible_queries: 5,
                    unanswerable_queries: 1,
                    started_at: "2026-12-10T11:00:00Z",
                    completed_at: "2026-12-10T11:01:00Z",
                  },
                ],
              }
        );
      }
      if (url.endsWith(`/api/v1/evaluation/runs/${run1Id}`)) return mockJsonResponse(runPayload(run1Id, 0.91));
      if (url.endsWith(`/api/v1/evaluation/runs/${run1Id}/progress`)) {
        return mockJsonResponse({
          run_id: run1Id,
          status: "completed",
          total_steps: 24,
          completed_steps: 24,
          percent_complete: 100,
          current_config: "D",
          current_query_code: "Q06",
        });
      }
      if (url.includes(`/api/v1/evaluation/runs/${run1Id}/results`)) {
        return mockJsonResponse({
          run_id: run1Id,
          total: 1,
          limit: 200,
          offset: 0,
          items: [
            {
              id: "r1",
              run_id: run1Id,
              query_id: "q1",
              query_code: "Q01",
              query_text: "Annual leave carryover days",
              category: "exact_keyword",
              config_code: "D",
              status: "success",
              error_message: null,
              latency_ms: 92.5,
              repetition_latencies_ms: [90, 95],
              eligible_for_ranking_metrics: true,
              is_unanswerable: false,
              total_relevant_count: 1,
              deduplicated_retrieved_count: 1,
              duplicate_retrieved_count: 0,
              cutoffs: {
                "5": {
                  k: 5,
                  precision: 0.2,
                  recall: 1.0,
                  f1: 0.33,
                  reciprocal_rank: 1.0,
                  average_precision: 1.0,
                  ndcg: 1.0,
                  hit: 1.0,
                  success: 1.0,
                  relevant_retrieved_count: 1,
                  retrieved_count: 1,
                },
              },
              retrieved_hits: [
                {
                  chunk_id: "c1",
                  document_id: "d1",
                  file_name: "leave_policy.pdf",
                  chunk_index: 2,
                  page_number: 1,
                  rank: 1,
                  score: 4.5,
                  rrf_score: 0.03,
                  matched_by: ["keyword", "semantic"],
                  relevance_grade: 3,
                  excerpt: "Employees may carry over up to 5 unused leave days.",
                },
              ],
            },
          ],
        });
      }
      if (url.endsWith("/api/v1/evaluation/runs/compare") && method === "POST") {
        return mockJsonResponse({
          cutoff_k: 5,
          runs: [
            {
              id: run1Id,
              dataset_id: dsId,
              dataset_name: "Eval Set v1",
              dataset_version: 1,
              status: "completed",
              selected_configs: ["A", "B", "C", "D"],
              top_k: 10,
              repetitions: 3,
              total_queries: 6,
              eligible_queries: 5,
              unanswerable_queries: 1,
              started_at: "2026-12-10T10:00:00Z",
              completed_at: "2026-12-10T10:01:00Z",
            },
            {
              id: run2Id,
              dataset_id: dsId,
              dataset_name: "Eval Set v1",
              dataset_version: 2,
              status: "completed",
              selected_configs: ["A", "B", "C", "D"],
              top_k: 10,
              repetitions: 3,
              total_queries: 6,
              eligible_queries: 5,
              unanswerable_queries: 1,
              started_at: "2026-12-10T11:00:00Z",
              completed_at: "2026-12-10T11:01:00Z",
            },
          ],
          points: [
            {
              run_id: run1Id,
              dataset_name: "Eval Set v1",
              dataset_version: 1,
              started_at: "2026-12-10T10:00:00Z",
              config_code: "D",
              config_name: "Config D",
              eligible_queries: 5,
              precision: 0.4,
              recall: 0.8,
              f1: 0.53,
              mrr: 0.9,
              map: 0.9,
              ndcg: 0.91,
              mean_latency_ms: 95.2,
              median_latency_ms: 93,
              p95_latency_ms: 103,
            },
            {
              run_id: run2Id,
              dataset_name: "Eval Set v1",
              dataset_version: 2,
              started_at: "2026-12-10T11:00:00Z",
              config_code: "D",
              config_name: "Config D",
              eligible_queries: 5,
              precision: 0.45,
              recall: 0.85,
              f1: 0.58,
              mrr: 0.92,
              map: 0.92,
              ndcg: 0.94,
              mean_latency_ms: 88.0,
              median_latency_ms: 86,
              p95_latency_ms: 96,
            },
          ],
          deltas: [
            {
              config_code: "D",
              baseline_run_id: run1Id,
              target_run_id: run2Id,
              precision_diff: 0.05,
              recall_diff: 0.05,
              f1_diff: 0.05,
              mrr_diff: 0.02,
              map_diff: 0.02,
              ndcg_diff: 0.03,
              mean_latency_ms_diff: -7.2,
              p95_latency_ms_diff: -7.0,
            },
          ],
        });
      }
      return mockJsonResponse({});
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Retrieval Evaluation$/i }));

    // Empty state shown prior to first benchmark run
    expect(await screen.findByText(/No Benchmark Runs Recorded Yet/i)).toBeInTheDocument();

    // Launch benchmark and wait for completion
    fireEvent.click(screen.getByRole("button", { name: /Run Benchmark/i }));
    expect(await screen.findByText(/Figure 1:/i)).toBeInTheDocument();
    expect(screen.getByText(/Figure 2:/i)).toBeInTheDocument();
    expect(screen.getByText(/Figure 3:/i)).toBeInTheDocument();
    expect(screen.getByText(/Figure 4:/i)).toBeInTheDocument();
    expect(screen.getByText(/Figure 5:/i)).toBeInTheDocument();
    expect(screen.getByText(/Figure 6:/i)).toBeInTheDocument();

    // Inspect query-level chunks
    expect(await screen.findByText(/Annual leave carryover days/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Inspect$/i }));
    expect(await screen.findByText(/leave_policy\.pdf/i)).toBeInTheDocument();
    expect(screen.getByText(/Grade 3/i)).toBeInTheDocument();

    // Select 2 runs and compare -> renders Figure 7
    const checkboxes = screen.getAllByRole("checkbox").slice(-2);
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(screen.getByRole("button", { name: /Compare Selected/i }));
    expect(await screen.findByText(/Figure 7:/i)).toBeInTheDocument();
  });

  it("runs Live Query-Wise Search Comparison across 3 panels, grades chunks, and renders charts", async () => {
    const cmpId = "cmp-live-1";
    const chunkA = "11111111-1111-1111-1111-111111111111";
    const chunkB = "22222222-2222-2222-2222-222222222222";
    const docId = "33333333-3333-3333-3333-333333333333";

    const buildComparisonPayload = (gradeForA: number | null) => ({
      id: cmpId,
      query_text: "annual leave carryover Q1",
      top_k: 5,
      candidate_k: 25,
      rrf_k: 60,
      filters_snapshot: {},
      corpus_snapshot: { total_documents: 3, total_chunks: 12 },
      created_at: "2026-12-10T14:00:00Z",
      methods: {
        keyword: {
          method: "keyword",
          display_name: "Keyword Search",
          algorithm_label: "PostgreSQL Full-Text Search",
          score_type: "PostgreSQL FTS (ts_rank_cd)",
          score_scale_note: "Lexical FTS rank.",
          reranked: false,
          latency_ms: 4.5,
          retrieval_ms: 4.5,
          rerank_ms: 0,
          keyword_candidates: 2,
          semantic_candidates: 0,
          total_results: 2,
          hits: [
            {
              rank: 1,
              chunk_id: chunkB,
              document_id: docId,
              source_id: "src-1",
              file_name: "faq.txt",
              file_path: "C:/docs/faq.txt",
              file_extension: ".txt",
              chunk_index: 2,
              page_number: 1,
              section_heading: "Overview",
              excerpt: "General HR FAQ summary.",
              content: "General HR FAQ summary.",
              raw_score: 0.42,
              score_type: "PostgreSQL FTS (ts_rank_cd)",
              keyword_score: 0.42,
              vector_score: null,
              rrf_score: null,
              rerank_score: null,
              matched_by: ["keyword"],
              relevance_grade: null,
              relevance_label: null,
            },
            {
              rank: 2,
              chunk_id: chunkA,
              document_id: docId,
              source_id: "src-1",
              file_name: "hr_leave.pdf",
              file_path: "C:/docs/hr_leave.pdf",
              file_extension: ".pdf",
              chunk_index: 0,
              page_number: 2,
              section_heading: "Leave Carryover",
              excerpt: "Up to 5 unused leave days may be carried over into Q1.",
              content: "Up to 5 unused leave days may be carried over into Q1.",
              raw_score: 0.31,
              score_type: "PostgreSQL FTS (ts_rank_cd)",
              keyword_score: 0.31,
              vector_score: null,
              rrf_score: null,
              rerank_score: null,
              matched_by: ["keyword"],
              relevance_grade: gradeForA,
              relevance_label: gradeForA === 3 ? "Highly relevant" : null,
            },
          ],
          metrics_at_5:
            gradeForA !== null && gradeForA >= 1
              ? { cutoff_k: 5, precision: 0.2, recall: 1.0, f1: 0.333, mrr: 0.5, ndcg: 0.631, relevant_retrieved_count: 1, total_positive_relevant: 1 }
              : null,
          metrics_at_10: null,
        },
        semantic: {
          method: "semantic",
          display_name: "Semantic Search",
          algorithm_label: "pgvector Dense Cosine Similarity",
          score_type: "pgvector Cosine Similarity",
          score_scale_note: "Dense cosine scale.",
          reranked: false,
          latency_ms: 14.2,
          retrieval_ms: 14.2,
          rerank_ms: 0,
          keyword_candidates: 0,
          semantic_candidates: 1,
          total_results: 1,
          hits: [
            {
              rank: 1,
              chunk_id: chunkA,
              document_id: docId,
              source_id: "src-1",
              file_name: "hr_leave.pdf",
              file_path: "C:/docs/hr_leave.pdf",
              file_extension: ".pdf",
              chunk_index: 0,
              page_number: 2,
              section_heading: "Leave Carryover",
              excerpt: "Up to 5 unused leave days may be carried over into Q1.",
              content: "Up to 5 unused leave days may be carried over into Q1.",
              raw_score: 0.8921,
              score_type: "pgvector Cosine Similarity",
              keyword_score: null,
              vector_score: 0.8921,
              rrf_score: null,
              rerank_score: null,
              matched_by: ["semantic"],
              relevance_grade: gradeForA,
              relevance_label: gradeForA === 3 ? "Highly relevant" : null,
            },
          ],
          metrics_at_5:
            gradeForA !== null && gradeForA >= 1
              ? { cutoff_k: 5, precision: 0.2, recall: 1.0, f1: 0.333, mrr: 1.0, ndcg: 1.0, relevant_retrieved_count: 1, total_positive_relevant: 1 }
              : null,
          metrics_at_10: null,
        },
        hybrid: {
          method: "hybrid",
          display_name: "Hybrid Search",
          algorithm_label: "FTS + Semantic + RRF + Cross-Encoder Reranking",
          score_type: "Cross-Encoder Logit (MiniLM)",
          score_scale_note: "Cross-Encoder logit + RRF score.",
          reranked: true,
          latency_ms: 28.6,
          retrieval_ms: 17.6,
          rerank_ms: 11.0,
          keyword_candidates: 2,
          semantic_candidates: 1,
          total_results: 2,
          hits: [
            {
              rank: 1,
              chunk_id: chunkA,
              document_id: docId,
              source_id: "src-1",
              file_name: "hr_leave.pdf",
              file_path: "C:/docs/hr_leave.pdf",
              file_extension: ".pdf",
              chunk_index: 0,
              page_number: 2,
              section_heading: "Leave Carryover",
              excerpt: "Up to 5 unused leave days may be carried over into Q1.",
              content: "Up to 5 unused leave days may be carried over into Q1.",
              raw_score: 4.85,
              score_type: "Cross-Encoder Logit (MiniLM)",
              keyword_score: 0.31,
              vector_score: 0.8921,
              rrf_score: 0.032,
              rerank_score: 4.85,
              matched_by: ["keyword", "semantic"],
              relevance_grade: gradeForA,
              relevance_label: gradeForA === 3 ? "Highly relevant" : null,
            },
            {
              rank: 2,
              chunk_id: chunkB,
              document_id: docId,
              source_id: "src-1",
              file_name: "faq.txt",
              file_path: "C:/docs/faq.txt",
              file_extension: ".txt",
              chunk_index: 2,
              page_number: 1,
              section_heading: "Overview",
              excerpt: "General HR FAQ summary.",
              content: "General HR FAQ summary.",
              raw_score: -1.4,
              score_type: "Cross-Encoder Logit (MiniLM)",
              keyword_score: 0.42,
              vector_score: null,
              rrf_score: 0.016,
              rerank_score: -1.4,
              matched_by: ["keyword"],
              relevance_grade: null,
              relevance_label: null,
            },
          ],
          metrics_at_5:
            gradeForA !== null && gradeForA >= 1
              ? { cutoff_k: 5, precision: 0.2, recall: 1.0, f1: 0.333, mrr: 1.0, ndcg: 1.0, relevant_retrieved_count: 1, total_positive_relevant: 1 }
              : null,
          metrics_at_10: null,
        },
      },
      top5_table: [
        {
          rank: 1,
          keyword: { chunk_id: chunkB, document_id: docId, file_name: "faq.txt", chunk_index: 2, raw_score: 0.42, score_type: "PostgreSQL FTS (ts_rank_cd)", relevance_grade: null, relevance_label: null, excerpt: "General HR FAQ summary." },
          semantic: { chunk_id: chunkA, document_id: docId, file_name: "hr_leave.pdf", chunk_index: 0, raw_score: 0.8921, score_type: "pgvector Cosine Similarity", relevance_grade: gradeForA, relevance_label: gradeForA === 3 ? "Highly relevant" : null, excerpt: "Up to 5 unused leave days..." },
          hybrid: { chunk_id: chunkA, document_id: docId, file_name: "hr_leave.pdf", chunk_index: 0, raw_score: 4.85, score_type: "Cross-Encoder Logit (MiniLM)", relevance_grade: gradeForA, relevance_label: gradeForA === 3 ? "Highly relevant" : null, excerpt: "Up to 5 unused leave days..." },
        },
        {
          rank: 2,
          keyword: { chunk_id: chunkA, document_id: docId, file_name: "hr_leave.pdf", chunk_index: 0, raw_score: 0.31, score_type: "PostgreSQL FTS (ts_rank_cd)", relevance_grade: gradeForA, relevance_label: gradeForA === 3 ? "Highly relevant" : null, excerpt: "Up to 5 unused leave days..." },
          semantic: null,
          hybrid: { chunk_id: chunkB, document_id: docId, file_name: "faq.txt", chunk_index: 2, raw_score: -1.4, score_type: "Cross-Encoder Logit (MiniLM)", relevance_grade: null, relevance_label: null, excerpt: "General HR FAQ summary." },
        },
        { rank: 3, keyword: null, semantic: null, hybrid: null },
        { rank: 4, keyword: null, semantic: null, hybrid: null },
        { rank: 5, keyword: null, semantic: null, hybrid: null },
      ],
      unique_candidates: [
        { chunk_id: chunkA, document_id: docId, file_name: "hr_leave.pdf", chunk_index: 0, page_number: 2, section_heading: "Leave Carryover", excerpt: "Up to 5 unused leave days may be carried over into Q1.", content: "Up to 5 unused leave days may be carried over into Q1.", keyword_rank: 2, semantic_rank: 1, hybrid_rank: 1, relevance_grade: gradeForA, relevance_label: gradeForA === 3 ? "Highly relevant" : null, notes: null },
        { chunk_id: chunkB, document_id: docId, file_name: "faq.txt", chunk_index: 2, page_number: 1, section_heading: "Overview", excerpt: "General HR FAQ summary.", content: "General HR FAQ summary.", keyword_rank: 1, semantic_rank: null, hybrid_rank: 2, relevance_grade: null, relevance_label: null, notes: null },
      ],
      relevant_rank_positions:
        gradeForA !== null && gradeForA >= 1
          ? [{ chunk_id: chunkA, document_id: docId, file_name: "hr_leave.pdf", chunk_index: 0, relevance_grade: gradeForA, relevance_label: "Highly relevant", excerpt: "Up to 5 unused leave days...", keyword_rank: 2, semantic_rank: 1, hybrid_rank: 1 }]
          : [],
      evaluation: {
        evaluation_sufficient: gradeForA !== null && gradeForA >= 1,
        sufficiency_reason:
          gradeForA !== null && gradeForA >= 1
            ? "Computed strictly from 1 positively relevant verified chunk(s)."
            : "No human relevance labels saved yet.",
        coverage_warning: null,
        labeled_chunks_count: gradeForA !== null ? 1 : 0,
        positive_relevant_count: gradeForA !== null && gradeForA >= 1 ? 1 : 0,
        total_unique_top5_chunks: 2,
        labeled_top5_chunks: gradeForA !== null ? 1 : 0,
        best_method: null,
        is_tie: gradeForA !== null && gradeForA >= 1,
        tied_methods: gradeForA !== null && gradeForA >= 1 ? ["semantic", "hybrid"] : [],
        winner_summary: gradeForA !== null && gradeForA >= 1 ? "Quality tie between Semantic Search and Hybrid Search." : null,
      },
    });

    let savedGrade: number | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/health") || url.endsWith("/api/v1/health/detailed")) {
        return mockJsonResponse({ status: "ok", app_name: "Enterprise Knowledge AI", environment: "test", components: { api: { status: "up", detail: "OK" } }, ai_mode: "hybrid", embedding_model: "BAAI/bge-small-en-v1.5", embedding_dimension: 384, openai_consent_granted: false, openai_key_configured: false });
      }
      if (url.endsWith("/api/v1/sources")) return mockJsonResponse([]);
      if (url.endsWith("/api/v1/conversations")) return mockJsonResponse([]);
      if (url.includes("/api/v1/documents")) return mockJsonResponse({ total: 2, items: [] });
      if (url.includes("/api/v1/search/compare?") || (url.endsWith("/api/v1/search/compare") && method === "GET")) {
        return mockJsonResponse(
          savedGrade !== null || url.includes("limit")
            ? [{ id: cmpId, query_text: "annual leave carryover Q1", top_k: 5, created_at: "2026-12-10T14:00:00Z", keyword_latency_ms: 4.5, semantic_latency_ms: 14.2, hybrid_latency_ms: 28.6, keyword_results: 2, semantic_results: 1, hybrid_results: 2, labeled_chunks_count: savedGrade !== null ? 1 : 0, positive_relevant_count: savedGrade === 3 ? 1 : 0, evaluation_sufficient: savedGrade === 3, best_method: null, is_tie: savedGrade === 3 }]
            : []
        );
      }
      if (url.endsWith("/api/v1/search/compare") && method === "POST") {
        return mockJsonResponse(buildComparisonPayload(null));
      }
      if (url.endsWith(`/api/v1/search/compare/${cmpId}/labels`) && method === "PUT") {
        savedGrade = 3;
        return mockJsonResponse(buildComparisonPayload(3));
      }
      return mockJsonResponse({});
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^Search Comparison$/i }));

    const input = await screen.findByPlaceholderText(/Enter a document heading/i);
    fireEvent.change(input, { target: { value: "annual leave carryover Q1" } });
    fireEvent.click(screen.getByRole("button", { name: /Compare Search Methods/i }));

    // 3 separated panels + native scores + Top-5 table + latency chart + unlabeled insufficiency notice
    expect(await screen.findByTestId("panel-keyword")).toBeInTheDocument();
    expect(screen.getByTestId("panel-semantic")).toBeInTheDocument();
    expect(screen.getByTestId("panel-hybrid")).toBeInTheDocument();
    expect(screen.getAllByText(/0\.8921/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Top-5 Retrieved Chunks Side-by-Side Table/i)).toBeInTheDocument();
    expect(screen.getAllByText(/No human relevance labels saved yet/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText(/Best-Performing Method:/i)).not.toBeInTheDocument();

    // Grade chunkA = 3 (Highly rel) -> activates grouped metrics chart, rank chart, and winner/tie banner
    fireEvent.click(screen.getAllByRole("button", { name: /3: Highly rel/i })[0]);
    expect(await screen.findByText(/Best-Performing Method: Quality Tie/i)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Live query metrics grouped bar chart/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Relevant chunk ranking comparison chart/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Retrieval latency comparison bar chart/i })).toBeInTheDocument();
  });
});
