import { type AnchorHTMLAttributes, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { ConfirmProvider, createTheme, LinkProvider, ThemeProvider, ToastProvider } from "@theyockaman/ui";
import { Shell } from "./components/Shell";
import { HostPage } from "./pages/HostPage";
import { HostsPage } from "./pages/HostsPage";
import { NetworkPage } from "./pages/NetworkPage";
import { PeoplePage } from "./pages/PeoplePage";
import { RunPage } from "./pages/RunPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import { SignInPage } from "./pages/SignInPage";
import { TasksPage } from "./pages/TasksPage";
import { SessionProvider } from "./session";
import "./styles.css";

/** The kit's look with a calm teal accent. */
const theme = createTheme({ brand: "#2f9e8f", font: 'Inter, "Segoe UI", system-ui, -apple-system, sans-serif', radius: 10 });

/** ui-kit links (nav bars, page headers) go through the router, so moving between pages doesn't reload. */
function RouterLink({ href, ...rest }: { href: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <Link to={href} {...rest} />;
}

export function App() {
  return (
    <ThemeProvider theme={theme} defaultMode="dark" storageKey="homelab_kit.theme">
      <ToastProvider position="bottom-center" max={3}>
        <ConfirmProvider>
          <BrowserRouter>
            <LinkProvider component={RouterLink}>
              <SessionProvider>
                <Shell>
                  <Routes>
                    <Route path="/" element={<HostsPage />} />
                    <Route path="/hosts/:id" element={<HostPage />} />
                    <Route path="/tasks" element={<TasksPage />} />
                    <Route path="/runs" element={<RunsPage />} />
                    <Route path="/runs/:id" element={<RunPage />} />
                    <Route path="/network" element={<NetworkPage />} />
                    <Route path="/settings" element={<SettingsPage />} />
                    <Route path="/people" element={<PeoplePage />} />
                    <Route path="/sign-in" element={<SignInPage />} />
                    <Route path="/setup" element={<SetupPage />} />
                    <Route path="*" element={<Navigate to="/" replace />} />
                  </Routes>
                </Shell>
              </SessionProvider>
            </LinkProvider>
          </BrowserRouter>
        </ConfirmProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
