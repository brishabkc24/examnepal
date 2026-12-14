import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

// The fonts travel with the app, so it reads the same offline and inside the phone app.
import "@fontsource-variable/bricolage-grotesque/standard.css";
import "@fontsource-variable/plus-jakarta-sans/index.css";
import "@fontsource-variable/noto-sans-devanagari/index.css";
import "./styles/app.css";
import "./styles/core.css";
import "./styles/shell.css";
import "./styles/home.css";
import "./styles/exam.css";
import "./styles/sitting.css";
import "./styles/results.css";

import { App } from "./App";
import { rememberInvite } from "./lib/api";

rememberInvite(); // before the first screen, so a friend's link is kept wherever the person goes next

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// On the website a service worker keeps the app's shell for a weak connection.
// Inside the phone app the files are already on the phone.
if (import.meta.env.PROD && "serviceWorker" in navigator && !("Capacitor" in window)) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  });
}
