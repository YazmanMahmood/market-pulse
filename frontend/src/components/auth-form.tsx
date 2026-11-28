"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Wordmark } from "@/components/brand";
import { IconMonitor, IconMoon, IconSun } from "@/components/icons";
import { ErrorNote, Field } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useTheme, type ThemeChoice } from "@/lib/theme";

/** Mirrors MIN_PASSWORD_LENGTH in the backend schema. */
const MIN_PASSWORD_LENGTH = 12;

/**
 * The pitch, written so it holds for any industry.
 *
 * The product is industry-agnostic and the first screen has to read that
 * way — a page that talks only about cement tells a clinic or a software
 * house that they are in the wrong place.
 */
const HIGHLIGHTS = [
  {
    title: "Matched to your business, not your sector",
    body: "What you buy, where you operate and who you compete with decide what reaches you. Everything else is filtered out.",
  },
  {
    title: "Facts and analysis, kept apart",
    body: "What a publisher reported sits above the line with its source; what a model concluded sits below it, with its assumptions.",
  },
  {
    title: "Nothing invented to fill a page",
    body: "Empty means nothing matched. Every figure traces back to an observation the platform stored, with a link to the original.",
  },
];

interface Props {
  mode: "login" | "signup";
}

export function AuthForm({ mode }: Props) {
  const isSignup = mode === "signup";
  const { login, signup } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (isSignup && password.length < MIN_PASSWORD_LENGTH) {
      setError(`Password must be at least ${MIN_PASSWORD_LENGTH} characters.`);
      return;
    }

    setSubmitting(true);
    try {
      if (isSignup) {
        await signup(email, password, fullName.trim() || undefined);
      } else {
        await login(email, password);
      }
      router.replace("/dashboard");
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Could not reach the server. Try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      {/* Pitch panel: hidden on phones, where it would push the form below the fold. */}
      <section
        className="relative hidden flex-col justify-between border-r p-12 lg:flex"
        style={{
          borderColor: "var(--color-hairline)",
          backgroundColor: "var(--color-surface)",
        }}
      >
        <Wordmark size={28} />

        <div className="max-w-md">
          <h1 className="text-[2.4rem] leading-[1.12] font-bold tracking-[-0.03em]">
            Know what moved your margin
            <span style={{ color: "var(--color-accent)" }}> before your customer does.</span>
          </h1>
          <p
            className="mt-5 text-[15px] leading-relaxed"
            style={{ color: "var(--color-ink-soft)" }}
          >
            Market Pulse reads the business press, public procurement notices and the open web
            every day, and surfaces only what touches your industry, your city and the inputs you
            actually buy.
          </p>

          <ul className="mt-10 space-y-5">
            {HIGHLIGHTS.map((item) => (
              <li key={item.title} className="flex gap-3.5">
                <span
                  aria-hidden
                  className="mt-[0.45rem] size-1.5 shrink-0 rounded-full"
                  style={{ backgroundColor: "var(--color-accent)" }}
                />
                <span>
                  <span className="block text-[14px] font-semibold">{item.title}</span>
                  <span
                    className="mt-0.5 block text-[13px] leading-relaxed"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    {item.body}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>

        <p className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          Built for businesses operating in Pakistan &middot; English and Urdu sources
        </p>
      </section>

      <section className="relative flex items-center justify-center px-5 py-12">
        <div className="absolute top-4 right-4">
          <ThemeSwitch />
        </div>

        <div className="w-full max-w-sm">
          <span className="lg:hidden">
            <Wordmark size={28} />
          </span>

          <h2 className="mt-8 text-[26px] leading-tight font-bold tracking-[-0.025em] lg:mt-0">
            {isSignup ? "Create your account" : "Welcome back"}
          </h2>
          <p className="mt-1.5 text-[13px]" style={{ color: "var(--color-ink-muted)" }}>
            {isSignup
              ? "A few minutes to describe your business. No card needed."
              : "Sign in to pick up where you left off."}
          </p>

          <form onSubmit={handleSubmit} className="mt-8 space-y-4">
            {isSignup ? (
              <Field
                label="Your name"
                value={fullName}
                onChange={setFullName}
                autoComplete="name"
                placeholder="Optional"
              />
            ) : null}

            <Field
              label="Email"
              type="email"
              value={email}
              onChange={setEmail}
              autoComplete="email"
              placeholder="you@company.pk"
              required
            />

            <Field
              label="Password"
              type="password"
              value={password}
              onChange={setPassword}
              autoComplete={isSignup ? "new-password" : "current-password"}
              hint={isSignup ? `At least ${MIN_PASSWORD_LENGTH} characters` : undefined}
              required
            />

            {error ? <ErrorNote>{error}</ErrorNote> : null}

            <button type="submit" disabled={submitting} className="btn-primary w-full">
              {submitting ? "Please wait…" : isSignup ? "Create account" : "Sign in"}
            </button>
          </form>

          <p className="mt-7 text-[13px]" style={{ color: "var(--color-ink-muted)" }}>
            {isSignup ? "Already have an account? " : "No account yet? "}
            <Link href={isSignup ? "/login" : "/signup"} className="link font-medium">
              {isSignup ? "Sign in" : "Create one"}
            </Link>
          </p>
        </div>
      </section>
    </main>
  );
}

/** A three-way theme toggle, small enough to sit in a corner. */
function ThemeSwitch() {
  const { choice, setChoice } = useTheme();

  const options: { value: ThemeChoice; label: string; icon: React.ReactNode }[] = [
    { value: "light", label: "Light", icon: <IconSun size={14} /> },
    { value: "dark", label: "Dark", icon: <IconMoon size={14} /> },
    { value: "system", label: "Match system", icon: <IconMonitor size={14} /> },
  ];

  return (
    <div
      role="group"
      aria-label="Appearance"
      className="inline-flex rounded-lg p-0.5"
      style={{ backgroundColor: "var(--color-sunken)" }}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          onClick={() => setChoice(option.value)}
          aria-pressed={choice === option.value}
          title={option.label}
          className="rounded-[0.4rem] px-2 py-1.5 transition-colors"
          style={
            choice === option.value
              ? {
                  backgroundColor: "var(--color-surface)",
                  color: "var(--color-ink)",
                  boxShadow: "var(--shadow-raise)",
                }
              : { color: "var(--color-ink-muted)" }
          }
        >
          {option.icon}
        </button>
      ))}
    </div>
  );
}
