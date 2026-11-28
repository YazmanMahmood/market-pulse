"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import {
  IconAlerts,
  IconBusiness,
  IconCheck,
  IconChevronDown,
  IconLogout,
  IconMenu,
  IconMonitor,
  IconMoon,
  IconRefresh,
  IconSearch,
  IconSettings,
  IconSun,
  IconUser,
} from "@/components/icons";
import { Badge, Menu, MenuItem, MenuLabel, MenuSeparator } from "@/components/ui";
import { ALERT_KIND_LABEL, type Alert } from "@/lib/alerts";
import { relativeTime } from "@/lib/format";
import { useAuth } from "@/lib/auth-context";
import { useTheme, type ThemeChoice } from "@/lib/theme";
import { useWorkspace } from "@/lib/workspace";

const SEVERITY_TONE = {
  critical: "critical",
  high: "serious",
  medium: "neutral",
} as const;

/**
 * The top bar.
 *
 * Everything here is global: which business you are in, what you are
 * searching, what is waiting for you, and who you are. Page-level actions
 * belong in the page's own header, so this bar stays the same height and
 * the same shape on every route.
 */
export function Topbar({
  onOpenNav,
  onOpenSearch,
  alerts,
  unseenCount,
  onMarkAlertsSeen,
}: {
  onOpenNav: () => void;
  onOpenSearch: () => void;
  alerts: Alert[];
  unseenCount: number;
  onMarkAlertsSeen: () => void;
}) {
  const { user, logout } = useAuth();
  const { business, refresh, loading } = useWorkspace();
  const { choice, setChoice } = useTheme();
  const router = useRouter();

  return (
    <header
      className="sticky top-0 z-30 border-b no-print"
      style={{
        borderColor: "var(--color-hairline)",
        backgroundColor: "color-mix(in oklch, var(--color-canvas) 85%, transparent)",
        backdropFilter: "blur(10px)",
      }}
    >
      <div className="flex h-14 items-center gap-2 px-3 sm:px-5">
        <button
          type="button"
          onClick={onOpenNav}
          aria-label="Open navigation"
          className="btn-quiet p-2 lg:hidden"
        >
          <IconMenu size={18} />
        </button>

        {/*
          The business context, not a switcher: the backend models one
          business per account, so offering a picker would promise something
          that does not exist. It links to the profile that defines it.
        */}
        <Link
          href="/profile"
          className="hidden min-w-0 items-center gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-[var(--color-sunken)] sm:flex"
        >
          <span
            className="grid size-6 shrink-0 place-items-center rounded-md text-[11px] font-bold"
            style={{ backgroundColor: "var(--color-accent-wash)", color: "var(--color-accent-ink)" }}
            aria-hidden
          >
            {business.name.slice(0, 1).toUpperCase()}
          </span>
          <span className="min-w-0">
            <span className="block max-w-44 truncate text-[13px] font-semibold">
              {business.name}
            </span>
          </span>
        </Link>

        <button
          type="button"
          onClick={onOpenSearch}
          className="ml-auto flex min-w-0 items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[12px] transition-colors sm:ml-4 sm:w-64 lg:w-80"
          style={{
            borderColor: "var(--color-hairline)",
            backgroundColor: "var(--color-surface)",
            color: "var(--color-ink-muted)",
          }}
        >
          <IconSearch size={14} />
          <span className="hidden flex-1 text-left sm:block">Search</span>
          <kbd
            className="hidden rounded border px-1 py-px font-mono text-[10px] sm:block"
            style={{ borderColor: "var(--color-hairline)" }}
          >
            ⌘K
          </kbd>
        </button>

        <div className="flex items-center gap-0.5 sm:ml-auto">
          <button
            type="button"
            onClick={refresh}
            disabled={loading}
            aria-label="Refresh workspace data"
            title="Refresh"
            className="btn-quiet p-2"
          >
            <IconRefresh size={16} className={loading ? "animate-spin" : ""} />
          </button>

          <NotificationMenu
            alerts={alerts}
            unseenCount={unseenCount}
            onOpen={onMarkAlertsSeen}
            onViewAll={() => router.push("/alerts")}
          />

          <ThemeMenu choice={choice} onChoose={setChoice} />

          <Menu
            label="Account"
            width={240}
            trigger={({ toggle }) => (
              <button
                type="button"
                onClick={toggle}
                aria-label="Account menu"
                className="btn-quiet gap-1 px-1.5 py-1.5"
              >
                <span
                  className="grid size-6 place-items-center rounded-full text-[11px] font-bold"
                  style={{
                    backgroundColor: "var(--color-sunken)",
                    color: "var(--color-ink-soft)",
                  }}
                  aria-hidden
                >
                  {(user?.full_name ?? user?.email ?? "?").slice(0, 1).toUpperCase()}
                </span>
                <IconChevronDown size={12} />
              </button>
            )}
          >
            {(close) => (
              <>
                <div className="px-2.5 py-2">
                  <p className="truncate text-[13px] font-semibold">
                    {user?.full_name ?? "Signed in"}
                  </p>
                  <p className="truncate text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {user?.email}
                  </p>
                </div>
                <MenuSeparator />
                <MenuItem
                  icon={<IconBusiness size={15} />}
                  onClick={() => {
                    close();
                    router.push("/profile");
                  }}
                >
                  Business profile
                </MenuItem>
                <MenuItem
                  icon={<IconSettings size={15} />}
                  onClick={() => {
                    close();
                    router.push("/settings");
                  }}
                >
                  Settings
                </MenuItem>
                <MenuItem
                  icon={<IconUser size={15} />}
                  onClick={() => {
                    close();
                    router.push("/settings?tab=account");
                  }}
                >
                  Account
                </MenuItem>
                <MenuSeparator />
                <MenuItem
                  icon={<IconLogout size={15} />}
                  tone="critical"
                  onClick={() => {
                    close();
                    void logout();
                  }}
                >
                  Sign out
                </MenuItem>
              </>
            )}
          </Menu>
        </div>
      </div>
    </header>
  );
}

function NotificationMenu({
  alerts,
  unseenCount,
  onOpen,
  onViewAll,
}: {
  alerts: Alert[];
  unseenCount: number;
  onOpen: () => void;
  onViewAll: () => void;
}) {
  const router = useRouter();

  return (
    <Menu
      label="Alerts"
      width={360}
      trigger={({ toggle }) => (
        <button
          type="button"
          onClick={() => {
            toggle();
            onOpen();
          }}
          aria-label={
            unseenCount > 0 ? `Alerts, ${unseenCount} new` : "Alerts"
          }
          className="btn-quiet relative p-2"
        >
          <IconAlerts size={16} />
          {unseenCount > 0 ? (
            <span
              className="absolute top-1 right-1 grid min-w-[1rem] place-items-center rounded-full px-1 text-[9px] font-bold text-white"
              style={{ backgroundColor: "var(--color-critical)" }}
            >
              {unseenCount > 9 ? "9+" : unseenCount}
            </span>
          ) : null}
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>
            {alerts.length === 0
              ? "Alerts"
              : `${alerts.length} active alert${alerts.length === 1 ? "" : "s"}`}
          </MenuLabel>

          {alerts.length === 0 ? (
            <p
              className="px-2.5 pb-3 text-[12px] leading-relaxed"
              style={{ color: "var(--color-ink-muted)" }}
            >
              Nothing collected has crossed your alert thresholds. Alerts are raised from
              stored observations, so quiet here means quiet in the data.
            </p>
          ) : (
            <ul className="max-h-80 overflow-y-auto scroll-subtle">
              {alerts.slice(0, 6).map((alert) => (
                <li key={alert.id}>
                  <button
                    type="button"
                    onClick={() => {
                      close();
                      router.push(alert.href);
                    }}
                    className="w-full rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-[var(--color-sunken)]"
                  >
                    <span className="flex items-center gap-2">
                      <Badge tone={SEVERITY_TONE[alert.severity]} solid>
                        {ALERT_KIND_LABEL[alert.kind]}
                      </Badge>
                      <span
                        className="ml-auto shrink-0 text-[10px]"
                        style={{ color: "var(--color-ink-muted)" }}
                      >
                        {relativeTime(alert.at)}
                      </span>
                    </span>
                    <span className="mt-1 block line-clamp-2 text-[12px] leading-snug font-medium">
                      {alert.title}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          <MenuSeparator />
          <MenuItem
            onClick={() => {
              close();
              onViewAll();
            }}
          >
            Manage alerts
          </MenuItem>
        </>
      )}
    </Menu>
  );
}

function ThemeMenu({
  choice,
  onChoose,
}: {
  choice: ThemeChoice;
  onChoose: (next: ThemeChoice) => void;
}) {
  const options: { value: ThemeChoice; label: string; icon: React.ReactNode }[] = [
    { value: "light", label: "Light", icon: <IconSun size={15} /> },
    { value: "dark", label: "Dark", icon: <IconMoon size={15} /> },
    { value: "system", label: "Match system", icon: <IconMonitor size={15} /> },
  ];

  return (
    <Menu
      label="Appearance"
      width={190}
      trigger={({ toggle }) => (
        <button
          type="button"
          onClick={toggle}
          aria-label="Appearance"
          title="Appearance"
          className="btn-quiet p-2"
        >
          {choice === "dark" ? (
            <IconMoon size={16} />
          ) : choice === "light" ? (
            <IconSun size={16} />
          ) : (
            <IconMonitor size={16} />
          )}
        </button>
      )}
    >
      {(close) => (
        <>
          {options.map((option) => (
            <MenuItem
              key={option.value}
              icon={option.icon}
              selected={choice === option.value}
              onClick={() => {
                onChoose(option.value);
                close();
              }}
            >
              <span className="flex items-center gap-2">
                {option.label}
                {choice === option.value ? (
                  <IconCheck size={13} className="ml-auto" />
                ) : null}
              </span>
            </MenuItem>
          ))}
        </>
      )}
    </Menu>
  );
}
