// One recorded walkthrough per user flow in features/. This one is the example app's Delete draft flow
// (features/delete-draft.md); replace it with your app's flows.
import { test, expect } from "@playwright/test";

test("deleting a draft removes it and focuses the list heading", async ({ page }) => {
  await page.goto("/");
  const draft = page.getByRole("listitem").filter({ hasText: "Quarterly update" });
  const dialog = page.getByRole("dialog", { name: "Delete Quarterly update?" });
  await expect(draft).toBeVisible();

  await draft.getByRole("button", { name: "Delete draft", exact: true }).click();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(draft).toBeVisible();

  await draft.getByRole("button", { name: "Delete draft", exact: true }).click();
  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(draft).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Saved drafts" })).toBeFocused();
});
