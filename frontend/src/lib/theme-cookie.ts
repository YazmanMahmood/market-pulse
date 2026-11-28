/**
 * Shared between the server layout and the client provider, so it lives in
 * a module with no "use client" directive.
 *
 * Importing a plain constant *from* a client module into a server component
 * does not give you the constant: across the server/client boundary every
 * export becomes a client reference, so the server would read a cookie
 * named after a proxy object and always miss. Keeping the name here is what
 * makes the server-side read work at all.
 */
export const THEME_COOKIE = "mp_theme";

export type ThemeChoice = "light" | "dark" | "system";

export function parseThemeChoice(value: string | undefined): ThemeChoice {
  return value === "dark" || value === "light" ? value : "system";
}
