import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
// NEW: ActiveCase — provider wraps App so its own header can consume the
// context too, alongside every tab nested inside it.
import { ActiveCaseProvider } from "./ActiveCaseContext.jsx";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ActiveCaseProvider>
      <App />
    </ActiveCaseProvider>
  </React.StrictMode>
);
