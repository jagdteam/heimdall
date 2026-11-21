import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles/base.css";
import "./styles/panel.css";
import "./styles/buttons.css";
import "./styles/chips.css";
import "./styles/status.css";
import "./styles/input.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
