// Bombadil explores the app on its own (clicks, typing, navigation) and checks these properties in every state.
// Start with three or four; each names a promise that must hold whatever a user does. Written from Bombadil's manual;
// not run in the session that wrote this template. Types: `npm install --save-dev @antithesishq/bombadil`.
import { extract, always, now, eventually } from "@antithesishq/bombadil";

// Bombadil's default properties and action generators (it also flags uncaught errors and console errors).
export * from "@antithesishq/bombadil/defaults";

const title = extract((state) => state.document.title);
const dialogOpen = extract((state) => state.document.querySelector("dialog[open]") !== null);
const heading = extract((state) => state.document.querySelector("main h1") !== null);
const errorBanner = extract((state) => state.document.querySelector("[role=alert]")?.textContent ?? null);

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
