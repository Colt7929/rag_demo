import * as React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { VerifyPage } from "./pages/VerifyPage";

const SessionPage = React.lazy(() =>
  import("./pages/SessionPage").then((m) => ({ default: m.SessionPage })),
);
const RunPage = React.lazy(() =>
  import("./pages/RunPage").then((m) => ({ default: m.RunPage })),
);
const LibraryPage = React.lazy(() =>
  import("./pages/LibraryPage").then((m) => ({ default: m.LibraryPage })),
);

function PageFallback() {
  return (
    <div className="flex h-full w-full items-center justify-center p-8">
      <div className="w-64 space-y-2.5">
        <div className="skeleton h-4 w-2/3" />
        <div className="skeleton h-3 w-full" />
      </div>
    </div>
  );
}

export function App() {
  return (
    <AppShell>
      <React.Suspense fallback={<PageFallback />}>
        <Routes>
          <Route path="/" element={<Navigate to="/verify" replace />} />
          <Route path="/verify" element={<VerifyPage />} />
          <Route path="/sessions/:sessionId" element={<SessionPage />} />
          <Route path="/runs/:id" element={<RunPage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/library/:docId" element={<LibraryPage />} />
          <Route path="*" element={<Navigate to="/verify" replace />} />
        </Routes>
      </React.Suspense>
    </AppShell>
  );
}
