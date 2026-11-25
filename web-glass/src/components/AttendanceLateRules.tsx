/** تنظیم قانون کسر تأخیر برای هر همکار، روزبه‌روز. فقط مدیر. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { enNum, faNum } from "../utils/fa";
import type { LateRulePerson } from "../types";
import { Icon } from "./Icon";

type DraftDay = {
  weekday: number;
  label: string;
  enabled: boolean;
  hh: string;
  mm: string;
  eh: string;
  em: string;
};

function splitClock(value: string | null | undefined, fallback: string): { hh: string; mm: string } {
  const source = (value || fallback).trim();
  if (!source || !source.includes(":")) return { hh: "", mm: "" };
  const [hh = "", mm = ""] = source.split(":");
  if (!hh || !mm) return { hh: "", mm: "" };
  return { hh: hh.padStart(2, "0").slice(0, 2), mm: mm.padStart(2, "0").slice(0, 2) };
}

function toDraft(person: LateRulePerson): DraftDay[] {
  return person.days.map((d) => {
    const start = splitClock(d.grace, "09:00");
    const end = splitClock(d.exit_time, "");
    return {
      weekday: d.weekday,
      label: d.label,
      enabled: d.enabled,
      hh: start.hh,
      mm: start.mm,
      eh: end.hh,
      em: end.mm,
    };
  });
}

function fingerprint(days: DraftDay[]): string {
  return days.map((d) => `${d.weekday}:${d.enabled ? 1 : 0}:${d.hh}:${d.mm}:${d.eh}:${d.em}`).join("|");
}

function ruleSummary(days: { enabled: boolean; grace: string; exit_time?: string | null }[]): string {
  const exit = days[0]?.exit_time || "";
  const sameExit = Boolean(exit) && days.every((d) => (d.exit_time || "") === exit);
  const exitBit = sameExit ? ` تا ${faNum(exit)}` : "";
  if (days.every((d) => !d.enabled)) {
    return sameExit ? `کسر خاموش · خروج ${faNum(exit)}` : "همه روزها خاموش";
  }
  if (days.every((d) => d.enabled) && days.every((d) => d.grace === days[0]?.grace)) {
    return `هر روز از ${faNum(days[0]?.grace || "09:00")}${exitBit}`;
  }
  const on = days.filter((d) => d.enabled).length;
  return sameExit ? `${faNum(on)} روز از ۷ · خروج ${faNum(exit)}` : `${faNum(on)} روز از ۷`;
}

function clockValue(hhRaw: string, mmRaw: string): string | null | false {
  const hh = enNum(hhRaw).replace(/\D/g, "");
  const mm = enNum(mmRaw).replace(/\D/g, "");
  if (!hh && !mm) return null;
  const hv = Number(hh);
  const mv = Number(mm);
  if (!hh || !mm || Number.isNaN(hv) || Number.isNaN(mv) || hv > 23 || mv > 59) return false;
  return `${String(hv).padStart(2, "0")}:${String(mv).padStart(2, "0")}`;
}

export function AttendanceLateRules({ onSaved }: { onSaved?: () => void }) {
  const [people, setPeople] = useState<LateRulePerson[]>([]);
  const [selected, setSelected] = useState("");
  const [draft, setDraft] = useState<DraftDay[]>([]);
  const [savedKey, setSavedKey] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const applyPerson = (person: LateRulePerson) => {
    const next = toDraft(person);
    setSelected(person.identity);
    setDraft(next);
    setSavedKey(fingerprint(next));
    setError("");
  };

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api
      .lateRules()
      .then((res) => {
        if (!alive) return;
        const list = res.people || [];
        setPeople(list);
        if (list[0]) applyPerson(list[0]);
        setLoading(false);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setError(e instanceof Error ? e.message : "قانون‌ها باز نشد");
        setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const person = people.find((p) => p.identity === selected);
  const dirty = fingerprint(draft) !== savedKey;

  const choose = (identity: string) => {
    if (identity === selected) return;
    if (dirty && !window.confirm("تغییرهای ذخیره‌نشده این فرد کنار گذاشته شود؟")) return;
    const next = people.find((p) => p.identity === identity);
    if (next) applyPerson(next);
  };

  const patch = (weekday: number, part: Partial<DraftDay>) => {
    setError("");
    setDraft((rows) => rows.map((d) => (d.weekday === weekday ? { ...d, ...part } : d)));
  };

  const save = async () => {
    if (!person) return;
    const days: { weekday: number; enabled: boolean; grace: string; exit_time: string | null }[] = [];
    for (const d of draft) {
      const grace = clockValue(d.hh, d.mm);
      if (!grace) {
        setError(`ساعت ورود ${d.label} را درست وارد کنید، مثلاً ۰۹ و ۰۰`);
        return;
      }
      const exitTime = clockValue(d.eh, d.em);
      if (exitTime === false) {
        setError(`ساعت خروج ${d.label} را درست وارد کنید، مثلاً ۱۸ و ۰۰`);
        return;
      }
      days.push({
        weekday: d.weekday,
        enabled: d.enabled,
        grace,
        exit_time: exitTime,
      });
    }
    setSaving(true);
    try {
      const res = await api.saveLateRules(person.identity, days);
      const fresh: LateRulePerson = { ...person, days: res.days };
      setPeople((list) => list.map((p) => (p.identity === person.identity ? fresh : p)));
      applyPerson(fresh);
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "ذخیره نشد");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="att-card glass att-span late-rules">
      <h3 className="att-card-title">
        <Icon name="clock" size={17} />
        قوانین کسر تأخیر
      </h3>
      <p className="late-lead">
        برای هر نفر مشخص کنید کدام روزها کسر تأخیر حساب شود و ساعت ورود همان روز چیست. تا پیش از ساعت ورود کسری نیست.
        بعد از آن، هر ۶۰ دقیقه تأخیر ۲۰ دقیقه کسر می‌شود و از خالص ساعت کم نمی‌شود.
        ساعت خروج فقط برای همان روز ذخیره می‌شود و همین‌جا دیده می‌شود.
      </p>
      {loading && <p className="pane-empty">در حال بارگذاری قانون‌ها…</p>}
      {!loading && !people.length && !error && <p className="pane-empty">همکاری برای تنظیم نیست</p>}
      {!loading && people.length > 0 && (
        <>
          <div className="late-people" role="tablist" aria-label="انتخاب همکار">
            {people.map((p) => {
              const active = p.identity === selected;
              return (
                <button
                  key={p.identity}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={`late-person ${active ? "active" : ""}`}
                  onClick={() => choose(p.identity)}
                >
                  <b>{p.name}</b>
                  <small>{ruleSummary(p.days)}</small>
                </button>
              );
            })}
          </div>
          <div className="late-days">
            {draft.map((d) => (
              <div key={d.weekday} className={`late-day ${d.enabled ? "" : "is-off"}`}>
                <span className="late-day-name">{d.label}</span>
                <button
                  type="button"
                  className={`late-switch ${d.enabled ? "on" : ""}`}
                  role="switch"
                  aria-checked={d.enabled}
                  aria-label={`${d.label}، ${d.enabled ? "کسر حساب شود" : "کسر حساب نشود"}`}
                  onClick={() => patch(d.weekday, { enabled: !d.enabled })}
                >
                  <span className="late-knob" aria-hidden="true" />
                  <span>{d.enabled ? "حساب شود" : "حساب نشود"}</span>
                </button>
                <div className="late-times">
                  <div className={`late-time ${d.enabled ? "" : "is-off"}`}>
                    <span className="late-time-label">ساعت ورود</span>
                    <span className="late-clock" dir="ltr">
                      <input
                        inputMode="numeric"
                        aria-label={`ساعت ورود ${d.label}`}
                        disabled={!d.enabled}
                        value={faNum(d.hh)}
                        onChange={(e) =>
                          patch(d.weekday, { hh: enNum(e.target.value).replace(/\D/g, "").slice(0, 2) })
                        }
                      />
                      <span className="late-colon">:</span>
                      <input
                        inputMode="numeric"
                        aria-label={`دقیقه ورود ${d.label}`}
                        disabled={!d.enabled}
                        value={faNum(d.mm)}
                        onChange={(e) =>
                          patch(d.weekday, { mm: enNum(e.target.value).replace(/\D/g, "").slice(0, 2) })
                        }
                      />
                    </span>
                  </div>
                  <div className="late-time">
                    <span className="late-time-label">ساعت خروج</span>
                    <span className="late-clock" dir="ltr">
                      <input
                        inputMode="numeric"
                        aria-label={`ساعت خروج ${d.label}`}
                        placeholder="—"
                        value={faNum(d.eh)}
                        onChange={(e) =>
                          patch(d.weekday, { eh: enNum(e.target.value).replace(/\D/g, "").slice(0, 2) })
                        }
                      />
                      <span className="late-colon">:</span>
                      <input
                        inputMode="numeric"
                        aria-label={`دقیقه خروج ${d.label}`}
                        placeholder="—"
                        value={faNum(d.em)}
                        onChange={(e) =>
                          patch(d.weekday, { em: enNum(e.target.value).replace(/\D/g, "").slice(0, 2) })
                        }
                      />
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>
          {error && <p className="late-error">{error}</p>}
          <div className="late-save-row">
            <button type="button" className="btn btn-primary" disabled={saving || !dirty} onClick={() => void save()}>
              {saving ? "در حال ذخیره…" : `ذخیره ${person?.name || "این فرد"}`}
            </button>
          </div>
        </>
      )}
      {!loading && error && !people.length && <p className="late-error">{error}</p>}
    </div>
  );
}
