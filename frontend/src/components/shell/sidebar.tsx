"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Logo, Wordmark } from "@/components/brand";
import { IconChevronDown, IconClose, IconPanel } from "@/components/icons";
import { humanise } from "@/lib/format";
import { GROUP_LABELS, NAV, appliesTo, isActive, type NavItem } from "@/lib/nav";
import { useWorkspace } from "@/lib/workspace";

/**
 * The sidebar.
 *
 * Three groups rather than one flat list of eleven: by the time a list of
 * destinations is longer than about seven, a reader stops reading it and
 * starts hunting. The groups are the product's own shape — what is being
 * watched, what has been worked out from it, and the workspace itself.
 *
 * Sections that do not apply to the signed-in business drop into a
 * collapsed group at the bottom rather than vanishing. A cement price is
 * noise to a software consultancy, but silently removing the route would
 * leave a reader who expected it with nothing to find.
 */
export function Sidebar({
  open,
  onClose,
  collapsed,
  onToggleCollapsed,
  alertCount,
}: {
  open: boolean;
  onClose: () => void;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  alertCount: number;
}) {
  const pathname = usePathname();
  const { business, capabilities, unread } = useWorkspace();
  const [showInactive, setShowInactive] = useState(false);

  const relevant = NAV.filter((item) => appliesTo(item, capabilities));
  const inactive = NAV.filter((item) => !appliesTo(item, capabilities));

  function badgeFor(item: NavItem): number {
    if (item.badge === "intelligence") return unread.intelligence;
    if (item.badge === "social") return unread.social;
    if (item.badge === "alerts") return alertCount;
    return 0;
  }

  const groups: NavItem["group"][] = ["intelligence", "analysis", "workspace"];

  return (
    <>
      {open ? (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={onClose}
          className="animate-fade fixed inset-0 z-40 bg-black/35 lg:hidden"
        />
      ) : null}

      <aside
        className={[
          "fixed inset-y-0 left-0 z-50 flex shrink-0 flex-col border-r",
          "transition-[transform,width] duration-200 lg:static lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
          collapsed ? "w-[3.75rem]" : "w-60",
        ].join(" ")}
        style={{
          borderColor: "var(--color-hairline)",
          backgroundColor: "var(--color-surface)",
        }}
      >
        <div
          className={`flex h-14 items-center border-b ${collapsed ? "justify-center px-2" : "justify-between px-4"}`}
          style={{ borderColor: "var(--color-hairline)" }}
        >
          <Link href="/dashboard" aria-label="Market Pulse home" onClick={onClose}>
            {collapsed ? <Logo size={22} /> : <Wordmark size={22} />}
          </Link>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="btn-quiet -mr-1.5 p-1.5 lg:hidden"
          >
            <IconClose size={16} />
          </button>
        </div>

        <nav
          className="scroll-subtle min-h-0 flex-1 overflow-y-auto px-2 py-3"
          aria-label="Sections"
        >
          {groups.map((group) => {
            const items = relevant.filter((item) => item.group === group);
            if (items.length === 0) return null;

            return (
              <div key={group} className="mb-4 last:mb-0">
                {!collapsed ? (
                  <p className="label px-2.5 pb-1.5">{GROUP_LABELS[group]}</p>
                ) : null}
                <ul className="space-y-px">
                  {items.map((item) => (
                    <NavRow
                      key={item.href}
                      item={item}
                      active={isActive(item, pathname)}
                      collapsed={collapsed}
                      badge={badgeFor(item)}
                      onNavigate={onClose}
                    />
                  ))}
                </ul>
              </div>
            );
          })}

          {inactive.length > 0 && !collapsed ? (
            <div className="mt-2">
              <button
                type="button"
                onClick={() => setShowInactive((value) => !value)}
                aria-expanded={showInactive}
                className="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold tracking-[0.06em] uppercase transition-colors hover:bg-[var(--color-sunken)]"
                style={{ color: "var(--color-ink-muted)" }}
              >
                <IconChevronDown
                  size={12}
                  className={`transition-transform ${showInactive ? "" : "-rotate-90"}`}
                />
                Not monitored
                <span className="tnum ml-auto opacity-70">{inactive.length}</span>
              </button>
              {showInactive ? (
                <>
                  <ul className="animate-fade mt-1 space-y-px">
                    {inactive.map((item) => (
                      <NavRow
                        key={item.href}
                        item={item}
                        active={isActive(item, pathname)}
                        collapsed={false}
                        badge={0}
                        muted
                        onNavigate={onClose}
                      />
                    ))}
                  </ul>
                  <p
                    className="mt-1.5 px-2.5 text-[11px] leading-relaxed"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    Nothing in your profile points at these yet. Each one still opens and
                    explains what would switch it on.
                  </p>
                </>
              ) : null}
            </div>
          ) : null}
        </nav>

        <div className="border-t p-2" style={{ borderColor: "var(--color-hairline)" }}>
          {!collapsed ? (
            <Link
              href="/profile"
              onClick={onClose}
              className="block rounded-lg px-2.5 py-2 transition-colors hover:bg-[var(--color-sunken)]"
            >
              <p className="truncate text-[13px] font-semibold">{business.name}</p>
              <p className="truncate text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                {humanise(business.category_key)} · {humanise(business.city_key)}
              </p>
            </Link>
          ) : null}

          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={`btn-quiet mt-1 hidden w-full lg:flex ${collapsed ? "justify-center px-0" : "justify-start"}`}
          >
            <IconPanel size={15} />
            {!collapsed ? <span className="text-[12px]">Collapse</span> : null}
          </button>
        </div>
      </aside>
    </>
  );
}

function NavRow({
  item,
  active,
  collapsed,
  badge,
  muted = false,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  collapsed: boolean;
  badge: number;
  muted?: boolean;
  onNavigate: () => void;
}) {
  const Icon = item.icon;

  return (
    <li>
      <Link
        href={item.href}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        title={collapsed ? item.label : item.description}
        className={`group relative flex items-center gap-2.5 rounded-lg py-2 text-[13px] font-medium transition-colors ${
          collapsed ? "justify-center px-0" : "px-2.5"
        }`}
        style={
          active
            ? { backgroundColor: "var(--color-accent-wash)", color: "var(--color-accent-ink)" }
            : { color: muted ? "var(--color-ink-muted)" : "var(--color-ink-soft)" }
        }
      >
        <Icon size={16} strokeWidth={active ? 1.9 : 1.6} />
        {!collapsed ? <span className="min-w-0 flex-1 truncate">{item.label}</span> : null}

        {badge > 0 ? (
          collapsed ? (
            <span
              aria-hidden
              className="absolute top-1.5 right-1.5 size-1.5 rounded-full"
              style={{ backgroundColor: "var(--color-accent)" }}
            />
          ) : (
            <span
              className="tnum rounded-full px-1.5 py-px text-[10px] font-bold"
              style={{
                backgroundColor: active ? "var(--color-accent)" : "var(--color-sunken)",
                color: active ? "#fff" : "var(--color-ink-muted)",
              }}
            >
              {badge > 99 ? "99+" : badge}
            </span>
          )
        ) : null}
      </Link>
    </li>
  );
}
