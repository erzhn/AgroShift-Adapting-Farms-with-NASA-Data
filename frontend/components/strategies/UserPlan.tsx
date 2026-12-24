"use client";

// «Мой вариант» (FR-4.8): фермер сам выбирает культуру на каждом поле.

import { useState } from "react";

import { createUserPlan, type GenerateResponse, type Strategy } from "../../lib/api/strategies";
import type { Dict, Lang } from "./i18n";
import css from "./strategies.module.css";

interface Props {
  data: GenerateResponse;
  onReady: (strategy: Strategy) => void;
  t: Dict;
  lang: Lang;
}

export default function UserPlan({ data, onReady, t, lang }: Props) {
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const changed = data.field_options.filter(
    (f) => (picked[f.field_id] ?? f.current_crop_id) !== f.current_crop_id,
  );

  async function calculate() {
    setBusy(true);
    setError(null);
    try {
      onReady(
        await createUserPlan(
          data.farm_id,
          changed.map((f) => ({ field_id: f.field_id, crop_id: picked[f.field_id] })),
        ),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={css.mine}>
      {data.field_options.map((f) => (
        <label key={f.field_id} className={css.mineField}>
          <span>
            {f.field_name}, {f.area_ha} {lang === "ru" ? "га" : "ha"}
          </span>
          <select
            value={picked[f.field_id] ?? f.current_crop_id}
            onChange={(e) => setPicked((p) => ({ ...p, [f.field_id]: e.target.value }))}
          >
            {f.crops.map((c) => (
              <option key={c.crop_id} value={c.crop_id}>
                {lang === "ru" ? c.crop_name_ru : c.crop_name_en}
                {c.crop_id === f.current_crop_id ? ` (${t.mine.now})` : ""}
              </option>
            ))}
          </select>
        </label>
      ))}
      <button
        type="button"
        className={css.primary}
        disabled={busy || changed.length === 0}
        onClick={() => void calculate()}
      >
        {busy ? t.loading : t.mine.calculate}
      </button>
      {error && (
        <p className={css.error} role="alert">
          {t.error}: {error}
        </p>
      )}
    </div>
  );
}
