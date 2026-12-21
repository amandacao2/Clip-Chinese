import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { makeQueryClient } from "@/lib/queryClient";
import { AuthProvider } from "@/auth/AuthContext";
import { useAuth } from "@/auth/useAuth";
import { Layout } from "@/components/Layout";
import { AuthPage } from "@/pages/AuthPage";
import { ClipPage } from "@/pages/ClipPage";
import { LibraryPage } from "@/pages/LibraryPage";
import { ReviewPage } from "@/pages/ReviewPage";
import { SearchPage } from "@/pages/SearchPage";
import { VocabPage } from "@/pages/VocabPage";

function RequireAuth({ children }: { children: ReactNode }) {
  const { ready, authenticated } = useAuth();
  if (!ready) return <div className="p-8 text-slate-500">Loading…</div>;
  return authenticated ? children : <Navigate to="/login" replace />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<AuthPage mode="login" />} />
      <Route path="/register" element={<AuthPage mode="register" />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<LibraryPage />} />
        <Route path="clips/:id" element={<ClipPage />} />
        <Route path="review" element={<ReviewPage />} />
        <Route path="vocab" element={<VocabPage />} />
        <Route path="search" element={<SearchPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App({ client = makeQueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
