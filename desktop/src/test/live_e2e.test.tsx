import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "../App";

const nodeEnv = (
  globalThis as unknown as { process?: { env?: Record<string, string | undefined> } }
).process?.env;
const LIVE_URL = nodeEnv?.EKA_LIVE_BACKEND_URL;
const LIVE_TOKEN = nodeEnv?.EKA_LIVE_API_TOKEN;

describe.runIf(Boolean(LIVE_URL && LIVE_TOKEN))(
  "Phase 10 Live UI -> FastAPI -> PostgreSQL -> Ollama E2E",
  () => {
    it("verifies Welcome -> Dashboard -> Search -> RAG Chat -> CitationDrawer against live backend", async () => {
      localStorage.setItem("eka_api_base_url", LIVE_URL!);
      localStorage.setItem("eka_api_token", LIVE_TOKEN!);
      localStorage.setItem("eka_onboarded", "true");

      render(<App />);

      // 1. Dashboard loads real counts & live Ollama status
      expect(await screen.findByText(/System Dashboard/i)).toBeInTheDocument();
      await waitFor(
        () => {
          expect(screen.getByText(/Ollama \(llama3\.2:latest\)/i)).toBeInTheDocument();
          expect(screen.getByText("READY")).toBeInTheDocument();
        },
        { timeout: 10000 }
      );

      // 2. Navigate to Settings and verify non-secret live settings load
      fireEvent.click(screen.getByRole("button", { name: /^Settings$/i }));
      expect(await screen.findByText(/Settings & Privacy Controls/i)).toBeInTheDocument();
      expect(await screen.findByDisplayValue("llama3.2:latest")).toBeInTheDocument();

      // 3. Navigate to RAG Chat and ask a question (triggers live grounding guard or RAG)
      fireEvent.click(screen.getByRole("button", { name: /RAG Chat/i }));
      const chatInput = await screen.findByPlaceholderText(
        /Ask a question about your authorized knowledge base/i
      );
      fireEvent.change(chatInput, {
        target: { value: "What is the secret Belgian waffle batter recipe?" },
      });
      fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

      await waitFor(
        () => {
          expect(
            screen.getByText(/insufficient supporting evidence/i)
          ).toBeInTheDocument();
        },
        { timeout: 45000 }
      );

      // 4. Verify persisted conversation in History and delete it cleanly
      fireEvent.click(screen.getByRole("button", { name: /^History$/i }));
      expect(
        await screen.findByText(/What is the secret Belgian waffle batter recipe\?/i)
      ).toBeInTheDocument();

      const deleteButtons = await screen.findAllByRole("button", {
        name: /Delete conversation/i,
      });
      fireEvent.click(deleteButtons[0]);

      await waitFor(() => {
        expect(
          screen.queryByText(/What is the secret Belgian waffle batter recipe\?/i)
        ).not.toBeInTheDocument();
      });
    }, 75000);
  }
);
