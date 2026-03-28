import { useState } from "react";
import { useGetReferenceSubstances } from "@workspace/api-client-react";
import type { Substance } from "@workspace/api-client-react";
import {
  Search, Database, AlertCircle, Droplets,
  ThermometerSun, Weight, Wind, Sun, Waves,
  Palette, FlaskConical,
} from "lucide-react";
import { motion } from "framer-motion";

// ── helpers ───────────────────────────────────────────────────────────────────

function colorDisplay(sub: Substance): string {
  if (!sub.color) return "—";
  return sub.color;
}

/**
 * Returns both Tпл and Tразл values when available, as separate items.
 * If only one exists, returns just that one.
 */
function tempRows(sub: Substance): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = [];
  if (sub.meltingPointC != null)
    rows.push({ label: "Tпл", value: `${sub.meltingPointC} °C` });
  if (sub.decompositionTempC != null)
    rows.push({ label: "Tразл", value: `${sub.decompositionTempC} °C` });
  return rows;
}

/**
 * Best solubility text to display.
 * Priority: solubilityEffective (numeric) → solubilityWater.qualitative → legacy solubility
 */
function solubilityDisplay(sub: Substance & { solubilityWater?: { qualitative?: string } }): {
  text: string;
  isNumeric: boolean;
} {
  if (sub.solubilityEffective && sub.solubilityEffective !== "—") {
    // Check if it looks like a numeric measurement (contains "g/")
    const isNumeric = sub.solubilityEffective.includes("g/") || sub.solubilityEffective.includes(" мл");
    return { text: sub.solubilityEffective, isNumeric };
  }
  const qual = sub.solubilityWater?.qualitative;
  if (qual && qual !== "—") return { text: qual, isNumeric: false };
  if (sub.solubility && sub.solubility !== "—") return { text: sub.solubility as string, isNumeric: false };
  return { text: "—", isNumeric: false };
}

const STABILITY_LABEL: Record<string, string> = {
  stable:             "устойчив",
  sensitive:          "чувствителен",
  reactive:           "реагирует",
  hygroscopic:        "гигроскопичен",
  highly_hygroscopic: "сильно гигроскопичен",
  unknown:            "—",
};

const STABILITY_COLOR: Record<string, string> = {
  stable:             "text-emerald-600",
  sensitive:          "text-amber-600",
  reactive:           "text-red-600",
  hygroscopic:        "text-sky-600",
  highly_hygroscopic: "text-sky-700",
  unknown:            "text-muted-foreground",
};

function StabilityBadge({ value }: { value: string }) {
  return (
    <span className={`${STABILITY_COLOR[value] ?? "text-muted-foreground"} font-medium`}>
      {STABILITY_LABEL[value] ?? value}
    </span>
  );
}

const SOLUB_CODE_LABEL: Record<string, string> = {
  very_soluble:          "очень хорошо растворим",
  soluble:               "хорошо растворим",
  moderately_soluble:    "умеренно растворим",
  slightly_soluble:      "малорастворим",
  practically_insoluble: "практически нерастворим",
  insoluble:             "нерастворим",
};

/**
 * Show stability grid only when there's something meaningful:
 * at least one field is NOT "stable" and NOT "unknown".
 */
function hasNotableStability(st: Substance["stability"]): boolean {
  if (!st) return false;
  const notable = ["sensitive", "reactive", "hygroscopic", "highly_hygroscopic"];
  return notable.includes(st.air) || notable.includes(st.light) || notable.includes(st.moisture);
}

// ── card ──────────────────────────────────────────────────────────────────────

type SubstanceExt = Substance & { solubilityWater?: { qualitative?: string } };

function SubstanceCard({ sub, index }: { sub: SubstanceExt; index: number }) {
  const temps = tempRows(sub);
  const { text: solText, isNumeric: solNumeric } = solubilityDisplay(sub);
  const st = sub.stability;

  const showStability = hasNotableStability(st);
  const footerNote = sub.colorNotes || st?.notes || null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.04 }}
      className="bg-card rounded-2xl border border-border/60 p-6 shadow-lg shadow-black/5 hover:shadow-xl hover:border-primary/30 transition-all group relative overflow-hidden flex flex-col"
    >
      {/* Watermark */}
      <div className="absolute top-0 right-0 p-4 opacity-5 group-hover:opacity-10 transition-opacity select-none">
        <span className="font-display font-bold text-6xl text-primary">
          {sub.formula.replace(/[^A-Za-z]/g, "")[0]}
        </span>
      </div>

      {/* Header */}
      <div className="flex justify-between items-start mb-4">
        <div>
          <h3 className="text-xl font-bold text-foreground leading-tight">{sub.name}</h3>
          <code className="text-sm font-semibold text-primary px-2 py-1 bg-primary/10 rounded-md inline-block mt-2">
            {sub.formula}
          </code>
        </div>
      </div>

      {/* Properties */}
      <div className="space-y-2.5 mt-4 flex-1">

        {/* Molar mass */}
        <Row icon={<Weight className="w-4 h-4 text-muted-foreground" />} label="Молярная масса">
          {sub.molarMass != null ? `${sub.molarMass} г/моль` : "—"}
        </Row>

        {/* Color */}
        <Row icon={<Palette className="w-4 h-4 text-muted-foreground" />} label="Цвет">
          {colorDisplay(sub) || "—"}
        </Row>

        {/* Temperature(s) — show both Tпл and Tразл when present */}
        {temps.length > 0 ? (
          temps.map(t => (
            <Row
              key={t.label}
              icon={<ThermometerSun className="w-4 h-4 text-muted-foreground" />}
              label={t.label}
            >
              {t.value}
            </Row>
          ))
        ) : (
          <Row icon={<ThermometerSun className="w-4 h-4 text-muted-foreground" />} label="Tпл / Tразл">
            —
          </Row>
        )}

        {/* Solubility */}
        <Row icon={<Droplets className="w-4 h-4 text-primary/70" />} label="Растворимость">
          <span>
            {solText}
            {/* Only append code badge when the effective text is a numeric measurement */}
            {solNumeric && sub.solubilityCode && sub.solubilityCode !== "unknown" && SOLUB_CODE_LABEL[sub.solubilityCode] && (
              <span className="ml-1.5 text-xs text-muted-foreground">
                ({SOLUB_CODE_LABEL[sub.solubilityCode]})
              </span>
            )}
          </span>
        </Row>

        {/* Stability — only shown when at least one value is noteworthy */}
        {showStability && st && (
          <div className="pt-2 border-t border-border/40">
            <div className="text-xs text-muted-foreground font-medium mb-1.5 flex items-center gap-1.5">
              <FlaskConical className="w-3.5 h-3.5" />
              Устойчивость
            </div>
            <div className="grid grid-cols-3 gap-1 text-xs">
              <StabilityItem icon={<Wind className="w-3 h-3" />}  label="воздух" value={st.air}      />
              <StabilityItem icon={<Sun className="w-3 h-3" />}   label="свет"   value={st.light}    />
              <StabilityItem icon={<Waves className="w-3 h-3" />} label="влага"  value={st.moisture} />
            </div>
          </div>
        )}
      </div>

      {/* Footer note */}
      {footerNote && (
        <p className="mt-4 pt-3 border-t border-border/40 text-xs text-muted-foreground leading-relaxed">
          {footerNote}
        </p>
      )}
    </motion.div>
  );
}

function Row({
  icon, label, children,
}: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2.5 text-sm">
      <span className="shrink-0 mt-0.5">{icon}</span>
      <span className="text-muted-foreground w-28 shrink-0">{label}</span>
      <span className="font-medium text-foreground break-words">{children}</span>
    </div>
  );
}

function StabilityItem({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="flex flex-col items-center gap-0.5 bg-muted/40 rounded-lg p-1.5">
      <span className="text-muted-foreground flex items-center gap-0.5">{icon}<span>{label}</span></span>
      <StabilityBadge value={value} />
    </div>
  );
}

// ── page ──────────────────────────────────────────────────────────────────────

export default function Reference() {
  const { data: substances, isLoading, error } = useGetReferenceSubstances();
  const [search, setSearch] = useState("");

  const filtered = (substances as SubstanceExt[] | undefined)?.filter(sub =>
    (sub.name ?? "").toLowerCase().includes(search.toLowerCase()) ||
    (sub.formula ?? "").toLowerCase().includes(search.toLowerCase())
  ) ?? [];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Page header */}
      <div className="mb-8 flex flex-col md:flex-row md:items-end justify-between gap-6">
        <div>
          <h1 className="text-3xl font-display font-bold text-foreground flex items-center gap-3">
            <Database className="w-8 h-8 text-primary" />
            Справочная база данных
          </h1>
          <p className="text-muted-foreground mt-2 max-w-2xl">
            Эталонные данные для проверки отчётов. 104 вещества с актуальными данными по устойчивости, растворимости и физическим свойствам.
          </p>
        </div>

        <div className="relative w-full md:w-96">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Поиск по названию или формуле..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-3 bg-white border border-border rounded-xl focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition-all shadow-sm"
          />
        </div>
      </div>

      {/* Count badge */}
      {!isLoading && !error && (
        <p className="text-sm text-muted-foreground mb-6">
          Показано {filtered.length} из {substances?.length ?? 0} веществ
        </p>
      )}

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {[1,2,3,4,5,6].map(i => (
            <div key={i} className="bg-card border border-border/50 rounded-2xl h-64 animate-pulse" />
          ))}
        </div>
      ) : error ? (
        <div className="bg-destructive/10 border border-destructive/20 text-destructive p-6 rounded-2xl flex items-start gap-4">
          <AlertCircle className="w-6 h-6 shrink-0" />
          <div>
            <h3 className="font-semibold text-lg">Не удалось загрузить базу данных</h3>
            <p className="opacity-80">Нет соединения с сервером. Попробуйте позже.</p>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filtered.length === 0 ? (
            <div className="col-span-full py-12 text-center text-muted-foreground border-2 border-dashed border-border rounded-2xl">
              Ничего не найдено для «{search}»
            </div>
          ) : (
            filtered.map((sub, i) => (
              <SubstanceCard key={sub.formula} sub={sub} index={i} />
            ))
          )}
        </div>
      )}
    </div>
  );
}
