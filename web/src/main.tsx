import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./report/report.css";

const container = document.getElementById("root");
if (container === null) {
  throw new Error("ChangeTwin: the #root element is missing from index.html");
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
