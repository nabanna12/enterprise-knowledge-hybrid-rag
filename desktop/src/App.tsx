import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppProvider, useApp } from "./contexts/AppContext";
import { AppShell } from "./layouts/AppShell";
import { ChatPage } from "./pages/ChatPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { HistoryPage } from "./pages/HistoryPage";
import { PreviewPage } from "./pages/PreviewPage";
import { SearchComparisonPage } from "./pages/SearchComparisonPage";
import { SearchPage } from "./pages/SearchPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SourcesPage } from "./pages/SourcesPage";
import { WelcomePage } from "./pages/WelcomePage";

function ActiveView() {
  const { activePage } = useApp();

  switch (activePage) {
    case "welcome":
      return <WelcomePage />;
    case "dashboard":
      return <DashboardPage />;
    case "sources":
      return <SourcesPage />;
    case "documents":
      return <DocumentsPage />;
    case "preview":
      return <PreviewPage />;
    case "search":
      return <SearchPage />;
    case "search-comparison":
      return <SearchComparisonPage />;
    case "evaluation":
      return <EvaluationPage />;
    case "chat":
      return <ChatPage />;
    case "history":
      return <HistoryPage />;
    case "settings":
      return <SettingsPage />;
    default:
      return <DashboardPage />;
  }
}

export default function App() {
  return (
    <ErrorBoundary>
      <AppProvider>
        <AppShell>
          <ActiveView />
        </AppShell>
      </AppProvider>
    </ErrorBoundary>
  );
}
