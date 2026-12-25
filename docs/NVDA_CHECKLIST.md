# NVDA Manual Screen-Reader Checklist

**Status:** `Pending human run` (automated contrast/focus/ARIA checks do **not** certify screen-reader compliance).

Test target: local build (`http://localhost:5173`) with NVDA on Windows (Chrome or Edge).

## 1. Skip Link & Navigation Landmarks
- [ ] Press `Tab` from browser address bar on landing & signed-in pages.
- [ ] Confirm NVDA announces `"Skip to main content, link"` and renders legibly in **Morning**, **Afternoon**, and **Night** themes.
- [ ] Activate with `Enter` and confirm focus moves into `<main id="main-content">`.
- [ ] Press `D` (landmarks shortcut) and verify `<header>`, `Main navigation`, `Active dietary constraints`, `<main>`, and `Cart summary` are announced cleanly.

## 2. Theme Switcher & Constraint Strip
- [ ] Verify active time-of-day theme button announces pressed state (`Morning`/`Afternoon`/`Night`, `"pressed"`).
- [ ] Toggle themes and confirm zero loss of focus or unexpected page jump.
- [ ] Confirm `Edit` button announces profile version (`"Edit dietary preferences (profile version N)"`).

## 3. Genie Chat Live Announcements
- [ ] Send a message; confirm NVDA announces `"Waiting for Genie response."` once at start (and at most every 15s), **not** every second.
- [ ] Confirm when Genie replies, NVDA announces `"Genie replied: ..."` cleanly without repeating historical messages on page reload.
- [ ] Verify inline high-value (`> ₹2,000`) approval region announces both `Step 1` and `Cancel preview` buttons clearly.

## 4. Modal & Drawer Focus Trap / Restore
- [ ] Open `ProfileModal` (`Edit`), press `Tab` / `Shift+Tab` through all controls; confirm focus stays trapped inside the modal.
- [ ] Press `Escape` to close; confirm focus returns to the `Edit` button.
- [ ] Repeat focus-trap + `Escape` + focus-restore check for `QuoteModal`, `ConfirmDialog`, `GenieDrawer`, and mobile `Cart` sheet.

## 5. Orders Live Stream & Sign-Out
- [ ] Place a small local order; confirm SSE status badge (`Live` / `Finalized`) announces cleanly without spam.
- [ ] Confirm `Cancel order` dialog announces title and description (`aria-labelledby` / `aria-describedby`).
- [ ] Sign out while order is active; confirm zero error alert is announced and focus lands cleanly on the Auth screen.
