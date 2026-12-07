// Bombadil explores the app on its own (clicks, typing, navigation) and checks these properties in every state.
// Start with three or four; each names a promise that must hold whatever a user does. Written for
// @antithesishq/bombadil 0.8.1 (package.json) and run by .github/workflows/verify-app.yml on the dialog example.
import { always, now, eventually } from "@antithesishq/bombadil";
import { actions, extract } from "@antithesishq/bombadil/browser";

// Bombadil's default properties and actions (it also flags uncaught errors, console errors and HTTP error codes).
export * from "@antithesishq/bombadil/browser/defaults";

const title = extract((state) => state.document.title);
const dialogOpen = extract((state) => state.document.querySelector("dialog[open]") !== null);
const heading = extract((state) => state.document.querySelector("main h1") !== null);
const errorBanner = extract((state) => state.document.querySelector("[role=alert]")?.textContent ?? null);
const nothingToUse = extract(
  (state) => state.document.querySelector("button, a[href], input, select, textarea, [tabindex]") === null,
);

// A flow's end state can leave nothing to click. The default actions then wait once and stop with "no actions
// available", since they never reload straight after a wait. Reload instead, so the run goes on from the start.
export const restartAtDeadEnd = actions(() => (nothingToUse.current ? ["Reload"] : []));

// 1. The page always has a title (a blank page or a crashed render has none).
export const hasTitle = always(() => title.current.trim().length > 0);

// 2. An open confirmation is always closed again, by the user or the app, within 30 seconds.
export const dialogsClose = always(
  now(() => dialogOpen.current).implies(eventually(() => !dialogOpen.current).within(30, "seconds")),
);

// 3. Whatever the user clicks, the main heading stays on the page (the app never renders an empty shell).
export const headingStays = always(() => heading.current);

// 4. No error banner is ever shown.
export const noErrorBanner = always(() => errorBanner.current === null);
