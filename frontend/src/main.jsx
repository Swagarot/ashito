import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "./index.css";
import App from "./App.jsx";
import AuthProvider from "./auth/AuthProvider.jsx";
import { startI18n } from "./i18n.js";

// BrowserRouter: real URLs (/trips/123) via the History API.
// AuthProvider: the logged-in user, available to every page.
// The chosen language's texts first (one small file), so the first paint is
// already in that language.
startI18n().finally(() =>
  createRoot(document.getElementById("root")).render(
    <StrictMode>
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </StrictMode>,
  ),
);
