"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { IconCheck, IconRefresh, IconSparkle } from "@/components/icons";
import {
  Badge,
  Banner,
  Chip,
  ErrorNote,
  Field,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SectionHeading,
  SelectField,
  SkeletonCards,
  Tag,
  type Option,
} from "@/components/ui";
import {
  ai,
  ApiError,
  businesses,
  catalog as catalogApi,
  type Business,
  type BusinessProfile,
  type BusinessSize,
  type WatchedItem,
} from "@/lib/api";
import { formatDate, humanise, ratio } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * The business profile.
 *
 * This is the input to everything else: the catalog keys drive the
 * rule-based matcher, the described profile drives the configuration model,
 * and the configuration drives what the agent goes looking for. Showing the
 * three layers in that order, with the configuration's *reasons* next to
 * each watched item, is the point of the page — it is what lets an owner
 * notice that the platform is watching cement because it thinks they pour
 * their own slabs, and correct it.
 *
 * Everything the backend accepts an edit for is editable here. Anything it
 * does not is rendered read-only rather than as a field that silently
 * discards what you typed.
 */

const SIZES: Option[] = [
  { value: "micro", label: "Micro (under 10 people)" },
  { value: "small", label: "Small (10–49)" },
  { value: "medium", label: "Medium (50–249)" },
  { value: "large", label: "Large (250+)" },
];

export default function ProfilePage() {
  return (
    <AppShell title="Business Profile">
      <ProfileBody />
    </AppShell>
  );
}

function ProfileBody() {
  const workspace = useWorkspace();
  const { business, config } = workspace;

  const catalog = useAsync(() => catalogApi.get(), []);
  const profile = useAsync(() => ai.profile(), [business.id]);

  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [regenerating, setRegenerating] = useState(false);

  const category = catalog.data?.categories.find((item) => item.key === business.category_key);
  const unmapped = business.category_key === "unmapped" || business.city_key === "unmapped";

  async function regenerate() {
    setRegenerating(true);
    setError(null);
    try {
      await ai.regenerateConfig();
      setBanner("Monitoring configuration rebuilt from the profile below.");
      workspace.refresh();
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The configuration could not be regenerated.",
      );
    } finally {
      setRegenerating(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Business Profile"
        description="What your intelligence is matched against. Every section below feeds what the platform collects and what it judges relevant."
        actions={
          <Link href="/onboarding" className="btn-ghost btn-sm">
            Re-run setup
          </Link>
        }
      />

      {banner ? (
        <Banner tone="good" onDismiss={() => setBanner(null)}>
          {banner}
        </Banner>
      ) : null}
      {error ? <ErrorNote>{error}</ErrorNote> : null}

      {unmapped ? (
        <ErrorNote>
          Your industry or city did not match the platform&rsquo;s catalog, so the rule-based
          feed cannot match anything yet. Picking one below switches it on.
        </ErrorNote>
      ) : null}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <BusinessCard
          // Remounted when the saved values change, which is what resets the
          // draft after a save without copying props into state.
          key={`${business.name}|${business.category_key}|${business.city_key}|${business.size}|${business.region_keys.join(",")}`}
          business={business}
          categories={(catalog.data?.categories ?? []).map((item) => ({
            value: item.key,
            label: item.label,
          }))}
          cities={(catalog.data?.regions.cities ?? []).map((item) => ({
            value: item.key,
            label: item.label,
          }))}
          provinces={catalog.data?.regions.provinces ?? []}
          onSaved={(next) => {
            workspace.setBusiness(next);
            setBanner("Business details saved. Future matching runs will use them.");
          }}
          onError={setError}
        />

        <InputsCard
          key={business.inputs.map((input) => input.key).join(",")}
          business={business}
          available={
            category?.key_inputs.map((input) => ({ key: input.key, label: input.label })) ?? []
          }
          onSaved={(next) => {
            workspace.setBusiness(next);
            setBanner("Tracked inputs saved.");
          }}
          onError={setError}
        />
      </div>

      {profile.status === "loading" ? (
        <div className="mt-5">
          <SkeletonCards count={1} lines={6} />
        </div>
      ) : profile.data ? (
        <div className="mt-5">
          <DescribedProfile
            profile={profile.data}
            onSaved={(next) => {
              profile.set(next);
              setBanner(
                "Profile saved. Rebuild the monitoring configuration below to apply it to what is collected.",
              );
            }}
            onError={setError}
          />
        </div>
      ) : (
        <div className="mt-5">
          <InfoNote>
            This business was set up through the short form rather than the assistant, so there
            is no described profile. Re-running setup through the assistant is what produces one
            — it is also what lets the configuration model work out what to monitor.
          </InfoNote>
        </div>
      )}

      {config ? (
        <section className="mt-6">
          <SectionHeading
            title={
              <span className="inline-flex items-center gap-1.5">
                <IconSparkle size={14} />
                What is monitored for you (v{config.version})
              </span>
            }
            hint="Derived from the profile above. Each item carries the reason the model gave for watching it."
            action={
              <button
                type="button"
                onClick={() => void regenerate()}
                disabled={regenerating}
                className="btn-ghost btn-sm"
              >
                <IconRefresh size={13} className={regenerating ? "animate-spin" : ""} />
                {regenerating ? "Rebuilding…" : "Rebuild from profile"}
              </button>
            }
          />

          <Panel>
            <p className="text-[13px] leading-relaxed">{config.payload.summary}</p>
            <Note className="mt-2">
              Refreshed every {config.monitoring_frequency_hours} hours.{" "}
              {config.payload.monitoring_frequency_reason}
            </Note>

            <div className="mt-5 grid gap-5 sm:grid-cols-2">
              <Watched title="Commodities and materials" items={config.payload.commodities} />
              <Watched title="Competitors" items={config.payload.competitors} />
              <Watched
                title="Government departments"
                items={config.payload.government_departments}
              />
              <Watched title="Economic indicators" items={config.payload.economic_indicators} />
              <Watched title="Regulatory areas" items={config.payload.regulatory_changes} />
              <Watched title="Project categories" items={config.payload.project_categories} />
              <Watched title="Tender categories" items={config.payload.tender_categories} />
              <Watched title="News sources" items={config.payload.news_sources} />
              <Watched title="Threats watched for" items={config.payload.threats} />
              <Watched title="Opportunities watched for" items={config.payload.opportunities} />
            </div>

            {config.payload.search_terms.length > 0 ? (
              <div className="mt-5">
                <p className="label mb-1.5">Search terms</p>
                <div className="flex flex-wrap gap-1.5">
                  {config.payload.search_terms.map((term) => (
                    <Tag key={term}>{term}</Tag>
                  ))}
                </div>
              </div>
            ) : null}

            <Note className="mt-4">
              Generated by {config.producer}
              {config.model ? ` (${config.model})` : ""} from the profile above on{" "}
              {formatDate(config.created_at)}. It decides what the monitoring agent looks for; it
              is not itself a finding.
            </Note>
          </Panel>
        </section>
      ) : null}

      <section className="mt-6">
        <Panel title="How matching works" hint="Why an item reaches you, and why most do not.">
          <ul className="space-y-2.5 text-[13px] leading-relaxed">
            <li>
              An item must be in your industry. Nothing from another sector reaches you, whatever
              else it mentions.
            </li>
            <li>
              Naming an input you track, or a region you operate in, raises its relevance score
              and its position in the feed.
            </li>
            <li>
              Stories about other countries are filtered out unless they also concern Pakistan.
            </li>
            <li>
              Every item carries the reasons it matched — open &ldquo;Why this?&rdquo; on any
              card in Market Intelligence.
            </li>
            <li>
              Agent findings are separate, and each shows the facts it was drawn from and the
              searches that retrieved them.
            </li>
          </ul>
          <Note className="mt-4">
            Profile edits apply to future matching runs, not retrospectively. Configuration
            revision <span className="font-mono">{business.config_version ?? "unknown"}</span>.
          </Note>
        </Panel>
      </section>
    </>
  );
}

/* --- Core business details ----------------------------------------------- */

function BusinessCard({
  business,
  categories,
  cities,
  provinces,
  onSaved,
  onError,
}: {
  business: Business;
  categories: Option[];
  cities: Option[];
  provinces: { key: string; label: string }[];
  onSaved: (next: Business) => void;
  onError: (message: string | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(business.name);
  const [categoryKey, setCategoryKey] = useState(business.category_key);
  const [cityKey, setCityKey] = useState(business.city_key);
  const [size, setSize] = useState<BusinessSize>(business.size);
  const [regions, setRegions] = useState<string[]>(business.region_keys);
  const [saving, setSaving] = useState(false);

  const dirty =
    name !== business.name ||
    categoryKey !== business.category_key ||
    cityKey !== business.city_key ||
    size !== business.size ||
    regions.join() !== business.region_keys.join();

  async function save() {
    setSaving(true);
    onError(null);
    try {
      const next = await businesses.update({
        name: name.trim(),
        category_key: categoryKey,
        city_key: cityKey,
        size,
        region_keys: regions,
      });
      onSaved(next);
      setEditing(false);
    } catch (caught) {
      onError(
        caught instanceof ApiError ? caught.message : "Those details could not be saved.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel
      title="Business"
      hint="The catalog keys the rule-based matcher uses."
      action={
        editing ? (
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setName(business.name);
                setCategoryKey(business.category_key);
                setCityKey(business.city_key);
                setSize(business.size);
                setRegions(business.region_keys);
              }}
              className="btn-quiet btn-sm"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void save()}
              disabled={saving || !dirty || !name.trim()}
              className="btn-primary btn-sm"
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        ) : (
          <button type="button" onClick={() => setEditing(true)} className="btn-ghost btn-sm">
            Edit
          </button>
        )
      }
    >
      {editing ? (
        <div className="space-y-3.5">
          <Field label="Company name" value={name} onChange={setName} />
          <SelectField
            label="Industry"
            value={categoryKey}
            options={
              categories.length > 0
                ? categories
                : [{ value: categoryKey, label: humanise(categoryKey) }]
            }
            onChange={setCategoryKey}
            hint="Determines which collected stories can reach you at all."
          />
          <SelectField
            label="Primary city"
            value={cityKey}
            options={
              cities.length > 0 ? cities : [{ value: cityKey, label: humanise(cityKey) }]
            }
            onChange={setCityKey}
          />
          <SelectField
            label="Size"
            value={size}
            options={SIZES}
            onChange={(next) => setSize(next as BusinessSize)}
          />
          <div>
            <p className="label mb-1.5">Regions covered</p>
            <div className="flex flex-wrap gap-2">
              {provinces.map((province) => (
                <Chip
                  key={province.key}
                  selected={regions.includes(province.key)}
                  onClick={() =>
                    setRegions((current) =>
                      current.includes(province.key)
                        ? current.filter((key) => key !== province.key)
                        : [...current, province.key],
                    )
                  }
                >
                  {province.label}
                </Chip>
              ))}
            </div>
            <Note className="mt-1.5">
              An item naming one of these scores higher. Leaving them empty matches on your city
              alone.
            </Note>
          </div>
        </div>
      ) : (
        <dl className="divide-y" style={{ borderColor: "var(--color-hairline)" }}>
          <Row label="Name" value={business.name} />
          <Row
            label="Industry"
            value={
              categories.find((item) => item.value === business.category_key)?.label ??
              humanise(business.category_key)
            }
          />
          <Row
            label="Primary city"
            value={
              cities.find((item) => item.value === business.city_key)?.label ??
              humanise(business.city_key)
            }
          />
          <Row label="Size" value={humanise(business.size)} />
          <Row
            label="Regions covered"
            value={
              business.region_keys.length > 0
                ? business.region_keys.map(humanise).join(", ")
                : humanise(business.city_key)
            }
          />
          <Row label="Added" value={formatDate(business.created_at)} />
        </dl>
      )}
    </Panel>
  );
}

function InputsCard({
  business,
  available,
  onSaved,
  onError,
}: {
  business: Business;
  available: { key: string; label: string }[];
  onSaved: (next: Business) => void;
  onError: (message: string | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [selected, setSelected] = useState(business.inputs.map((input) => input.key));
  const [custom, setCustom] = useState("");
  const [customs, setCustoms] = useState(business.inputs.filter((input) => input.is_custom));
  const [saving, setSaving] = useState(false);

  const labelFor = useMemo(() => {
    const map = new Map<string, string>();
    for (const input of available) map.set(input.key, input.label);
    for (const input of business.inputs) map.set(input.key, input.label);
    for (const input of customs) map.set(input.key, input.label);
    return map;
  }, [available, business.inputs, customs]);

  async function save() {
    setSaving(true);
    onError(null);
    try {
      const next = await businesses.update({
        inputs: selected.map((key) => ({
          key,
          label: labelFor.get(key) ?? humanise(key),
          is_custom: customs.some((input) => input.key === key),
        })),
      });
      onSaved(next);
      setEditing(false);
    } catch (caught) {
      onError(caught instanceof ApiError ? caught.message : "Those inputs could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  function addCustom() {
    const trimmed = custom.trim();
    if (!trimmed) return;
    const key = trimmed.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
    if (!key || selected.includes(key)) {
      setCustom("");
      return;
    }
    setCustoms((current) => [...current, { key, label: trimmed, is_custom: true }]);
    setSelected((current) => [...current, key]);
    setCustom("");
  }

  const options = [...available, ...customs.map((input) => ({ key: input.key, label: input.label }))];

  return (
    <Panel
      title="Inputs you track"
      hint="A story or tender naming one of these scores higher in your feed."
      action={
        editing ? (
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setSelected(business.inputs.map((input) => input.key));
                setCustoms(business.inputs.filter((input) => input.is_custom));
              }}
              className="btn-quiet btn-sm"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void save()}
              disabled={saving}
              className="btn-primary btn-sm"
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        ) : (
          <button type="button" onClick={() => setEditing(true)} className="btn-ghost btn-sm">
            Edit
          </button>
        )
      }
    >
      {editing ? (
        <div className="space-y-3.5">
          {options.length === 0 ? (
            <Note>
              The catalog lists no standard inputs for this industry. Add your own below.
            </Note>
          ) : (
            <div className="flex flex-wrap gap-2">
              {options.map((input) => (
                <Chip
                  key={input.key}
                  selected={selected.includes(input.key)}
                  onClick={() =>
                    setSelected((current) =>
                      current.includes(input.key)
                        ? current.filter((key) => key !== input.key)
                        : [...current, input.key],
                    )
                  }
                >
                  {selected.includes(input.key) ? <IconCheck size={11} /> : null}
                  {input.label}
                </Chip>
              ))}
            </div>
          )}

          <div className="flex gap-2">
            <input
              value={custom}
              onChange={(event) => setCustom(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  addCustom();
                }
              }}
              placeholder="Add something you buy or sell"
              className="input flex-1"
            />
            <button
              type="button"
              onClick={addCustom}
              disabled={!custom.trim()}
              className="btn-ghost btn-sm"
            >
              Add
            </button>
          </div>
        </div>
      ) : business.inputs.length === 0 ? (
        <Note>
          None selected — your feed is matched on industry and region only. Adding the materials,
          stock or services you buy is what makes a cost story reach you.
        </Note>
      ) : (
        <ul className="flex flex-wrap gap-1.5">
          {business.inputs.map((input) => (
            <li key={input.key}>
              <Tag>
                {input.label}
                {input.is_custom ? (
                  <span style={{ color: "var(--color-ink-muted)" }}>custom</span>
                ) : null}
              </Tag>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/* --- The described profile ----------------------------------------------- */

const TEXT_FIELDS: { key: keyof BusinessProfile; label: string; multiline?: boolean }[] = [
  { key: "industry", label: "Industry, in your words" },
  { key: "sub_industry", label: "Sub-industry" },
  { key: "description", label: "What the business does", multiline: true },
  { key: "revenue_range", label: "Revenue range" },
];

const LIST_FIELDS: { key: keyof BusinessProfile; label: string; hint: string }[] = [
  { key: "products_services", label: "Products and services", hint: "What you sell." },
  { key: "operating_cities", label: "Operating cities", hint: "Where you work." },
  { key: "operating_regions", label: "Operating regions", hint: "Provinces or wider areas." },
  { key: "suppliers", label: "Suppliers", hint: "Who you buy from." },
  { key: "competitors", label: "Competitors", hint: "Who you compete with." },
  { key: "major_expenses", label: "Main expenses", hint: "What your money goes on." },
  { key: "market_dependencies", label: "Market dependencies", hint: "What your demand rides on." },
  { key: "risks", label: "Risks you worry about", hint: "What would hurt." },
  { key: "goals", label: "Business objectives", hint: "What you are trying to do." },
];

function DescribedProfile({
  profile,
  onSaved,
  onError,
}: {
  profile: BusinessProfile;
  onSaved: (next: BusinessProfile) => void;
  onError: (message: string | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Partial<BusinessProfile>>({});
  const [saving, setSaving] = useState(false);

  const value = <K extends keyof BusinessProfile>(key: K): BusinessProfile[K] =>
    (draft[key] ?? profile[key]) as BusinessProfile[K];

  async function save() {
    setSaving(true);
    onError(null);
    try {
      const next = await ai.updateProfile(draft);
      onSaved(next);
      setDraft({});
      setEditing(false);
    } catch (caught) {
      onError(
        caught instanceof ApiError ? caught.message : "The profile could not be saved.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel
      title="What you told the assistant"
      hint="This is what the configuration model reads. The more specific it is, the narrower and more useful the feed."
      action={
        <div className="flex items-center gap-2">
          <Badge tone={profile.completeness > 0.7 ? "good" : "warning"} solid>
            {ratio(profile.completeness)} complete
          </Badge>
          {editing ? (
            <>
              <button
                type="button"
                onClick={() => {
                  setEditing(false);
                  setDraft({});
                }}
                className="btn-quiet btn-sm"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void save()}
                disabled={saving || Object.keys(draft).length === 0}
                className="btn-primary btn-sm"
              >
                {saving ? "Saving…" : "Save"}
              </button>
            </>
          ) : (
            <button type="button" onClick={() => setEditing(true)} className="btn-ghost btn-sm">
              Edit
            </button>
          )}
        </div>
      }
    >
      {editing ? (
        <div className="grid gap-4 sm:grid-cols-2">
          {TEXT_FIELDS.map((field) => (
            <div key={String(field.key)} className={field.multiline ? "sm:col-span-2" : ""}>
              <Field
                label={field.label}
                multiline={field.multiline}
                value={(value(field.key) as string | null) ?? ""}
                onChange={(next) =>
                  setDraft((current) => ({ ...current, [field.key]: next || null }))
                }
              />
            </div>
          ))}

          {LIST_FIELDS.map((field) => (
            <div key={String(field.key)}>
              <Field
                label={field.label}
                hint={`${field.hint} Separate with commas.`}
                value={((value(field.key) as string[]) ?? []).join(", ")}
                onChange={(next) =>
                  setDraft((current) => ({
                    ...current,
                    [field.key]: next
                      .split(",")
                      .map((entry) => entry.trim())
                      .filter(Boolean),
                  }))
                }
              />
            </div>
          ))}

          <div className="sm:col-span-2">
            <InfoNote>
              Saving updates the profile only. Rebuilding the monitoring configuration below is
              what applies the change to what gets collected.
            </InfoNote>
          </div>
        </div>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <ReadField label="Industry" value={profile.industry} />
            <ReadField label="Sub-industry" value={profile.sub_industry} />
            <ReadField label="What the business does" value={profile.description} wide />
            {LIST_FIELDS.map((field) => (
              <ReadField
                key={String(field.key)}
                label={field.label}
                value={profile[field.key] as string[] | null}
              />
            ))}
            <ReadField label="Revenue range" value={profile.revenue_range} />
            <ReadField label="Past revenue" value={profile.historical_revenue} />
          </div>

          {profile.skipped_fields.length > 0 ? (
            <Note className="mt-4">
              Skipped during setup: {profile.skipped_fields.join(", ")}. Filling these in narrows
              what the platform looks for.
            </Note>
          ) : null}

          {profile.category_rationale ? (
            <Note className="mt-2">
              Filed under <strong>{profile.category_key ?? "no catalog industry"}</strong>:{" "}
              {profile.category_rationale}
              {profile.category_confidence !== null
                ? ` (confidence ${ratio(profile.category_confidence)})`
                : ""}
            </Note>
          ) : null}

          <Note className="mt-2">
            Written by {profile.producer}
            {profile.model ? ` (${profile.model})` : ""}
            {profile.updated_at ? `, last updated ${formatDate(profile.updated_at)}` : ""}. Revenue
            figures are stored encrypted and shown only to you.
          </Note>
        </>
      )}
    </Panel>
  );
}

/* --- Small pieces --------------------------------------------------------- */

function Watched({ title, items }: { title: string; items: WatchedItem[] }) {
  if (!items || items.length === 0) return null;
  return (
    <div>
      <p className="label mb-1.5">{title}</p>
      <ul className="space-y-1.5">
        {items.map((item) => (
          <li key={item.name} className="text-[13px] leading-snug">
            <span className="font-medium">{item.name}</span>
            <span style={{ color: "var(--color-ink-muted)" }}> — {item.reason}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ReadField({
  label,
  value,
  wide,
}: {
  label: string;
  value: string | string[] | null;
  wide?: boolean;
}) {
  const text = Array.isArray(value) ? value.join(", ") : value;
  return (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <p className="label">{label}</p>
      {text ? (
        <p className="mt-1 text-[13px] leading-relaxed">{text}</p>
      ) : (
        <p className="mt-1 text-[13px]" style={{ color: "var(--color-ink-muted)" }}>
          not given
        </p>
      )}
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        {label}
      </dt>
      <dd className="text-right text-[13px]">{value}</dd>
    </div>
  );
}
