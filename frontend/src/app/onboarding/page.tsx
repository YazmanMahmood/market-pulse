"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  businesses,
  catalog as catalogApi,
  type BusinessInput,
  type BusinessSize,
  type Catalog,
  type Category,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { AiOnboardingChat } from "@/components/ai-chat";
import { BarChart } from "@/components/charts/bar-chart";
import { Meter } from "@/components/charts/meter";
import { Chip, ErrorNote, Field, Tag } from "@/components/ui";
import { FullPageLoader, Wordmark } from "@/components/brand";

const SIZES: { key: BusinessSize; label: string; hint: string }[] = [
  { key: "micro", label: "Micro", hint: "1-4 people" },
  { key: "small", label: "Small", hint: "5-25 people" },
  { key: "medium", label: "Medium", hint: "26-100 people" },
  { key: "large", label: "Large", hint: "100+ people" },
];

const STEPS = ["Business", "Location", "What you buy", "Review"] as const;

/**
 * Two ways in, and the form is not a fallback bolted on.
 *
 * The assistant is offered first because it asks questions that fit the
 * business rather than the catalog, and it collects a dozen things the form
 * never asked for. But it needs an inference endpoint, and a signup flow that
 * dies with its model provider is not one anybody should run -- so the
 * original four-step wizard is still here, unchanged, one click away, and it
 * is what the chat falls back to on a 503.
 */
type Mode = "assistant" | "form";

export default function OnboardingPage() {
  const { user, loading } = useAuth();
  const router = useRouter();

  const [mode, setMode] = useState<Mode>("assistant");
  const [needsOnboarding, setNeedsOnboarding] = useState(false);
  const [data, setData] = useState<Catalog | null>(null);
  const [step, setStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [name, setName] = useState("");
  const [categoryKey, setCategoryKey] = useState<string | null>(null);
  const [subcategoryKey, setSubcategoryKey] = useState<string | null>(null);
  const [cityKey, setCityKey] = useState<string | null>(null);
  const [regionKeys, setRegionKeys] = useState<string[]>([]);
  const [inputKeys, setInputKeys] = useState<string[]>([]);
  const [customInputs, setCustomInputs] = useState<BusinessInput[]>([]);
  const [customDraft, setCustomDraft] = useState("");
  const [size, setSize] = useState<BusinessSize>("small");

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    void catalogApi
      .get()
      .then(setData)
      .catch(() => setError("Could not load the category list."));
  }, []);

  useEffect(() => {
    // Skip onboarding entirely if this account already has a business.
    // Nothing renders until this resolves: the assistant opens a conversation
    // as soon as it mounts, and an account that already has a business gets a
    // 409 for it -- so mounting before the answer is known shows an error to
    // someone who is about to be redirected anyway.
    if (!user) return;
    void businesses.mine().then((found) => {
      if (found) router.replace("/dashboard");
      else setNeedsOnboarding(true);
    });
  }, [user, router]);

  const category: Category | null = useMemo(
    () => data?.categories.find((c) => c.key === categoryKey) ?? null,
    [data, categoryKey],
  );

  function pickCategory(key: string) {
    const next = data?.categories.find((c) => c.key === key);
    setCategoryKey(key);
    setSubcategoryKey(null);
    // Pre-fill the config defaults; the owner edits them in step 3.
    setInputKeys(
      next
        ? next.key_inputs.filter((i) => i.default_selected).map((i) => i.key)
        : [],
    );
    setCustomInputs([]);
  }

  function toggle(list: string[], key: string, set: (next: string[]) => void) {
    set(list.includes(key) ? list.filter((k) => k !== key) : [...list, key]);
  }

  function addCustomInput() {
    const label = customDraft.trim();
    if (!label) return;
    const slug = label
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .slice(0, 40);
    const key = "custom_" + slug;
    if (!slug || customInputs.some((i) => i.key === key)) return;
    setCustomInputs([...customInputs, { key, label, is_custom: true }]);
    setCustomDraft("");
  }

  async function submit() {
    if (!categoryKey || !cityKey) return;
    setSaving(true);
    setError(null);
    const chosen = (category?.key_inputs ?? [])
      .filter((i) => inputKeys.includes(i.key))
      .map((i) => ({ key: i.key, label: i.label, is_custom: false }));
    try {
      await businesses.create({
        name: name.trim(),
        category_key: categoryKey,
        subcategory_key: subcategoryKey,
        city_key: cityKey,
        region_keys: regionKeys,
        inputs: [...chosen, ...customInputs],
        size,
      });
      router.replace("/dashboard");
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not save. Try again.",
      );
      setSaving(false);
    }
  }

  if (loading || !data || !needsOnboarding) {
    return <FullPageLoader message="Loading categories" />;
  }

  const canAdvance =
    (step === 0 && name.trim().length >= 2 && categoryKey !== null) ||
    (step === 1 && cityKey !== null) ||
    step >= 2;

  const selectedCount = inputKeys.length + customInputs.length;

  if (mode === "assistant") {
    return (
      <main className="mx-auto max-w-5xl px-5 py-10">
        <Wordmark size={26} />
        <h1 className="mt-8 text-3xl font-semibold tracking-tight text-[var(--color-ink)]">
          Tell us about your business
        </h1>
        <p className="mt-2 max-w-2xl text-sm text-[var(--color-ink-soft)]">
          The assistant asks what is relevant to your industry, then builds the monitoring
          configuration from your answers. Skip anything you would rather not share.
        </p>
        <div className="mt-6">
          <AiOnboardingChat
            onComplete={() => router.replace("/dashboard")}
            onFallback={() => setMode("form")}
          />
        </div>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-3xl px-5 py-10">
      <Wordmark size={26} />
      <h1 className="mt-8 text-3xl font-semibold tracking-tight text-[var(--color-ink)]">
        Set up your business
      </h1>
      <p className="mt-2 text-sm text-[var(--color-ink-soft)]">
        This decides which market events reach your feed.
      </p>
      <button
        type="button"
        onClick={() => setMode("assistant")}
        className="mt-3 text-[13px] underline-offset-2 hover:underline"
        style={{ color: "var(--color-accent)" }}
      >
        Talk to the assistant instead
      </button>

      <ol className="mt-6 flex gap-2" aria-label="Progress">
        {STEPS.map((title, index) => (
          <li key={title} className="flex-1">
            <button
              type="button"
              onClick={() => index < step && setStep(index)}
              disabled={index > step}
              className={
                "w-full rounded-lg border px-3 py-2.5 text-left text-xs transition " +
                (index === step
                  ? "border-[var(--color-accent)] bg-[var(--color-accent-wash)] text-[var(--color-accent)]"
                  : index < step
                    ? "border-[var(--color-hairline)] text-[var(--color-ink-soft)] hover:border-[var(--color-hairline)] hover:bg-[var(--color-sunken)]"
                    : "border-dashed border-[var(--color-hairline)] text-[var(--color-ink-muted)]")
              }
            >
              <span className="block font-medium">
                {index + 1}. {title}
              </span>
            </button>
          </li>
        ))}
      </ol>

      <section className="mt-8">
        {step === 0 && (
          <div className="space-y-6">
            <Field
              label="Business name"
              value={name}
              onChange={setName}
              placeholder="e.g. Shaheen Builders"
            />

            <div>
              <span className="label">Category</span>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {data.categories.map((c) => (
                  <button
                    key={c.key}
                    type="button"
                    onClick={() => pickCategory(c.key)}
                    className={
                      "rounded-xl border p-4 text-left transition duration-200 " +
                      (categoryKey === c.key
                        ? "border-[var(--color-accent)] bg-[var(--color-accent-wash)]"
                        : "border-[var(--color-hairline)] hover:border-[var(--color-hairline)] hover:bg-[var(--color-sunken)]")
                    }
                  >
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="font-medium text-[var(--color-ink)]">{c.label}</span>
                      {c.label_ur && (
                        <span className="text-sm text-[var(--color-ink-muted)]">
                          {c.label_ur}
                        </span>
                      )}
                    </span>
                    <span className="mt-1 block text-xs text-[var(--color-ink-muted)]">
                      {c.description}
                    </span>
                    <span className="mt-3 block text-[11px] text-[var(--color-ink-muted)]">
                      {c.key_inputs.length} cost inputs &middot;{" "}
                      {c.entity_count} organisations watched
                    </span>
                  </button>
                ))}
              </div>
            </div>

            {category && (
              <div>
                <span className="label">
                  What kind of {category.label.toLowerCase()}?
                </span>
                <div className="mt-2 flex flex-wrap gap-2">
                  {category.subcategories.map((s) => (
                    <Chip
                      key={s.key}
                      selected={subcategoryKey === s.key}
                      onClick={() =>
                        setSubcategoryKey(
                          subcategoryKey === s.key ? null : s.key,
                        )
                      }
                    >
                      {s.label}
                    </Chip>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {step === 1 && (
          <div className="space-y-6">
            <div>
              <span className="label">Main city</span>
              <div className="mt-2 flex flex-wrap gap-2">
                {data.regions.cities.map((c) => (
                  <Chip
                    key={c.key}
                    selected={cityKey === c.key}
                    onClick={() => setCityKey(c.key)}
                  >
                    {c.label} <span className="opacity-60">{c.label_ur}</span>
                  </Chip>
                ))}
              </div>
            </div>
            <div>
              <span className="label">Also operating in</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Optional. Your main city is always included.
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {data.regions.provinces.map((p) => (
                  <Chip
                    key={p.key}
                    selected={regionKeys.includes(p.key)}
                    onClick={() => toggle(regionKeys, p.key, setRegionKeys)}
                  >
                    {p.label}
                  </Chip>
                ))}
              </div>
            </div>
          </div>
        )}

        {step === 2 && category && (
          <div className="space-y-6">
            <div>
              <span className="label">Costs that matter to you</span>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Pre-filled from the {category.label.toLowerCase()} profile.
                Click a bar to add or remove it. Longer bars mean more phrases
                the matcher watches for.
              </p>
            </div>
            <BarChart
              unit="phrases watched"
              onSelect={(key) => toggle(inputKeys, key, setInputKeys)}
              data={category.key_inputs.map((i) => ({
                key: i.key,
                label: i.label,
                value: i.keyword_count,
                active: inputKeys.includes(i.key),
              }))}
            />
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex-1">
                <Field
                  label="Add your own"
                  value={customDraft}
                  onChange={setCustomDraft}
                  placeholder="e.g. imported fittings"
                  onEnter={addCustomInput}
                />
              </div>
              <button
                type="button"
                onClick={addCustomInput}
                className="btn-ghost py-2.5"
              >
                Add
              </button>
            </div>
            {customInputs.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {customInputs.map((i) => (
                  <Chip
                    key={i.key}
                    selected
                    onClick={() =>
                      setCustomInputs(
                        customInputs.filter((c) => c.key !== i.key),
                      )
                    }
                  >
                    {i.label} &times;
                  </Chip>
                ))}
              </div>
            )}
            <div>
              <span className="label">Size</span>
              <div className="mt-2 flex flex-wrap gap-2">
                {SIZES.map((s) => (
                  <Chip
                    key={s.key}
                    selected={size === s.key}
                    onClick={() => setSize(s.key)}
                  >
                    {s.label} <span className="opacity-60">{s.hint}</span>
                  </Chip>
                ))}
              </div>
            </div>
          </div>
        )}

        {step === 3 && category && (
          <div className="space-y-6">
            <Meter
              value={selectedCount}
              total={category.key_inputs.length + customInputs.length}
              label="cost inputs tracked"
              caption={
                category.entity_count +
                " organisations and " +
                category.event_types.length +
                " event types watched"
              }
            />
            <dl className="card grid gap-4 p-5 text-sm sm:grid-cols-2">
              <Row term="Business" value={name} />
              <Row term="Category" value={category.label} />
              <Row
                term="Type"
                value={
                  category.subcategories.find((s) => s.key === subcategoryKey)
                    ?.label ?? "-"
                }
              />
              <Row
                term="City"
                value={
                  data.regions.cities.find((c) => c.key === cityKey)?.label ??
                  "-"
                }
              />
              <Row
                term="Regions"
                value={
                  regionKeys.length ? regionKeys.join(", ") : "Main city only"
                }
              />
              <Row
                term="Size"
                value={SIZES.find((s) => s.key === size)?.label ?? size}
              />
            </dl>
            <div>
              <p className="text-sm font-medium">
                Event types you will be alerted to
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {category.event_types.map((e) => (
                  <Tag key={e.key}>{e.label}</Tag>
                ))}
              </div>
            </div>
          </div>
        )}
      </section>

      {error && (
        <div className="mt-5">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}

      <div className="mt-8 flex items-center justify-between">
        <button
          type="button"
          onClick={() => setStep(Math.max(0, step - 1))}
          disabled={step === 0}
          className="rounded-lg px-3 py-2 text-sm text-[var(--color-ink-soft)] transition hover:bg-[var(--color-sunken)] hover:text-[var(--color-ink)] disabled:opacity-30"
        >
          Back
        </button>
        {step < STEPS.length - 1 ? (
          <button
            type="button"
            onClick={() => setStep(step + 1)}
            disabled={!canAdvance}
            className="btn-primary"
          >
            Continue
          </button>
        ) : (
          <button
            type="button"
            onClick={() => void submit()}
            disabled={saving}
            className="btn-primary"
          >
            {saving ? "Saving..." : "Finish setup"}
          </button>
        )}
      </div>
    </main>
  );
}

function Row({ term, value }: { term: string; value: string }) {
  return (
    <div>
      <dt className="label">{term}</dt>
      <dd className="mt-1 font-medium text-[var(--color-ink)]">{value || "-"}</dd>
    </div>
  );
}
