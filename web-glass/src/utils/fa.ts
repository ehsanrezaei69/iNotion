/** ابزارهای فارسی: ارقام فارسی، تاریخ شمسی، تبدیل جلالی، NLP */

const FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];

/** تبدیل همه ارقام لاتین به فارسی */
export function faNum(input: string | number | null | undefined): string {
  if (input === null || input === undefined) return "";
  return String(input).replace(/[0-9]/g, (d) => FA_DIGITS[Number(d)]);
}

/** جدا کننده هزارگان فارسی */
export function faThousands(n: number): string {
  return faNum(n.toLocaleString("en-US").replace(/,/g, "٬"));
}

/** تبدیل ارقام فارسی و عربی به لاتین (برای پردازش ورودی کاربر) */
export function enNum(input: string): string {
  return input
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
}

/* ── تبدیل میلادی ↔ جلالی (پورت از نسخه فعلی) ── */
export interface JDate {
  jy: number;
  jm: number;
  jd: number;
}
export interface GDate {
  gy: number;
  gm: number;
  gd: number;
}

export function gregorianToJalali(gy: number, gm: number, gd: number): JDate {
  const gdm = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  const gy2 = gm > 2 ? gy + 1 : gy;
  let days =
    355666 +
    365 * gy +
    Math.floor((gy2 + 3) / 4) -
    Math.floor((gy2 + 99) / 100) +
    Math.floor((gy2 + 399) / 400) +
    gd +
    gdm[gm - 1];
  let jy = -1595 + 33 * Math.floor(days / 12053);
  days %= 12053;
  jy += 4 * Math.floor(days / 1461);
  days %= 1461;
  if (days > 365) {
    jy += Math.floor((days - 1) / 365);
    days = (days - 1) % 365;
  }
  let jm: number, jd: number;
  if (days < 186) {
    jm = 1 + Math.floor(days / 31);
    jd = 1 + (days % 31);
  } else {
    jm = 7 + Math.floor((days - 186) / 30);
    jd = 1 + ((days - 186) % 30);
  }
  return { jy, jm, jd };
}

export function jalaliToGregorian(jy: number, jm: number, jd: number): GDate {
  const jy2 = jy + 1595;
  let days =
    -355668 + 365 * jy2 + Math.floor(jy2 / 33) * 8 + Math.floor(((jy2 % 33) + 3) / 4) + jd;
  days += jm < 7 ? (jm - 1) * 31 : (jm - 7) * 30 + 186;
  let gy = 400 * Math.floor(days / 146097);
  days %= 146097;
  if (days > 36524) {
    gy += 100 * Math.floor((days - 1) / 36524);
    days = (days - 1) % 36524;
    if (days >= 365) days += 1;
  }
  gy += 4 * Math.floor(days / 1461);
  days %= 1461;
  if (days > 365) {
    gy += Math.floor((days - 1) / 365);
    days = (days - 1) % 365;
  }
  let gd = days + 1;
  const leap = (gy % 4 === 0 && gy % 100 !== 0) || gy % 400 === 0;
  const sal = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  let gm = 1;
  for (let i = 1; i <= 12; i++) {
    if (gd <= sal[i]) {
      gm = i;
      break;
    }
    gd -= sal[i];
  }
  return { gy, gm, gd };
}

export function jalaliMonthLength(jy: number, jm: number): number {
  if (jm <= 6) return 31;
  if (jm <= 11) return 30;
  const g = jalaliToGregorian(jy, 12, 30);
  const n = gregorianToJalali(g.gy, g.gm, g.gd);
  return n.jm === 12 ? 30 : 29;
}

export const JALALI_MONTHS = [
  "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
  "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
];
export const GREG_MONTHS_FA = [
  "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
  "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
];
export const WEEK_DAYS_FA = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"];
export const WEEK_DAYS_SHORT = ["ش", "ی", "د", "س", "چ", "پ", "ج"];

export function todayYmd(): string {
  const n = new Date();
  return ymd(n.getFullYear(), n.getMonth() + 1, n.getDate());
}

export function ymd(gy: number, gm: number, gd: number): string {
  return `${gy}-${String(gm).padStart(2, "0")}-${String(gd).padStart(2, "0")}`;
}

export function parseYmd(s: string): GDate {
  const [y, m, d] = (s || "").split("-").map(Number);
  return { gy: y, gm: m, gd: d };
}

/** تاریخ کامل فارسی: «شنبه ۲۵ شهریور ۱۴۰۵» */
export function faDateFull(isoDate?: string | null): string {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return faNum(isoDate);
  return d.toLocaleDateString("fa-IR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

/** تاریخ کوتاه فارسی: «۲۵ شهریور» */
export function faDateShort(isoDate?: string | null): string {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return faNum(isoDate);
  return d.toLocaleDateString("fa-IR", { day: "numeric", month: "short" });
}

/** تاریخ + سال: «۲۵ شهریور ۱۴۰۵» */
export function faDateMed(isoDate?: string | null): string {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate.slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return faNum(isoDate);
  return d.toLocaleDateString("fa-IR", { day: "numeric", month: "long", year: "numeric" });
}

/** ساعت فارسی: «۰۸:۳۰» */
/** ساعت و دقیقه به وقت تهران، مستقل از منطقهٔ زمانی مرورگر. */
export function tehranClock(iso?: string | null): { hour: number; minute: number } | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Tehran",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(d);
  const hour = Number(parts.find((p) => p.type === "hour")?.value);
  const minute = Number(parts.find((p) => p.type === "minute")?.value);
  if (Number.isNaN(hour) || Number.isNaN(minute)) return null;
  return { hour, minute };
}

export function faClock(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleTimeString("fa-IR", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Tehran",
  });
}

/** تاریخ‌و‌ساعت فارسی کوتاه */
export function faDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return faNum(iso);
  return `${d.toLocaleDateString("fa-IR", { day: "numeric", month: "short", timeZone: "Asia/Tehran" })} · ${d.toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Tehran" })}`;
}

/** مقدار datetime-local از ISO (UTC یا محلی) */
export function toDatetimeLocalValue(raw?: string | null): string {
  if (!raw) return "";
  const s = raw.trim();
  const hasTz = /Z$/i.test(s) || /[+-]\d{2}:?\d{2}$/.test(s);
  if (!hasTz) return s.slice(0, 16);
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s.slice(0, 16);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** برچسب وضعیت سررسید */
export function dueClass(due?: string | null): "" | "overdue" | "due-soon" {
  if (!due) return "";
  const d = due.slice(0, 10);
  const today = todayYmd();
  if (d < today) return "overdue";
  const soon = new Date();
  soon.setDate(soon.getDate() + 3);
  if (d <= ymd(soon.getFullYear(), soon.getMonth() + 1, soon.getDate())) return "due-soon";
  return "";
}

export function fmtMinutesFa(total?: number | null): string {
  const mins = Number(total || 0);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (!h) return `${faNum(m)} دقیقه`;
  if (!m) return `${faNum(h)} ساعت`;
  return `${faNum(h)} ساعت و ${faNum(m)} دقیقه`;
}

/* ── برچسب‌های فارسی ── */
export const STATUS_FA: Record<string, string> = {
  todo: "باید انجام شود",
  doing: "در حال انجام",
  done: "انجام شده",
};
export const PRIORITY_FA: Record<string, string> = {
  high: "فوری",
  medium: "متوسط",
  low: "کم",
};
export const RECURRENCE_FA: Record<string, string> = {
  daily: "روزانه",
  weekly: "هفتگی",
  monthly: "ماهانه",
};
export const ATT_STATUS_FA: Record<string, string> = {
  present: "حاضر",
  open: "داخل شرکت",
  absent: "غایب",
  leave: "مرخصی",
  weekend: "تعطیل",
  remote: "دورکاری",
  holiday: "تعطیل رسمی",
};
export const LEAVE_TYPE_FA: Record<string, string> = {
  daily: "روزانه",
  hourly: "ساعتی",
  sick: "استعلاجی",
  remote: "دورکاری",
};
export const LEAVE_STATUS_FA: Record<string, string> = {
  pending: "در انتظار تأیید",
  approved: "تأیید شد",
  rejected: "رد شد",
};

/* ── NLP سریع برای افزودن تسک ── */
export interface NlpResult {
  title: string;
  due_at: string | null;
  priority: "high" | "medium" | "low";
}

export function parseNlp(text: string): NlpResult {
  const today = new Date();
  const result: NlpResult = { title: text, due_at: null, priority: "medium" };
  const lower = text.toLowerCase();
  const fmt = (d: Date) => ymd(d.getFullYear(), d.getMonth() + 1, d.getDate());
  if (lower.includes("پس‌فردا") || lower.includes("پسفردا")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 2);
    result.due_at = fmt(d);
  } else if (lower.includes("فردا")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 1);
    result.due_at = fmt(d);
  } else if (lower.includes("هفته دیگر") || lower.includes("هفته‌ی دیگر")) {
    const d = new Date(today);
    d.setDate(d.getDate() + 7);
    result.due_at = fmt(d);
  } else if (lower.includes("ماه دیگر")) {
    const d = new Date(today);
    d.setMonth(d.getMonth() + 1);
    result.due_at = fmt(d);
  } else if (lower.includes("امروز")) {
    result.due_at = fmt(today);
  }
  if (lower.includes("مهم") || lower.includes("فوری") || lower.includes("ضروری")) {
    result.priority = "high";
  } else if (lower.includes("کم‌اهمیت") || lower.includes("کم اهمیت")) {
    result.priority = "low";
  }
  return result;
}

/** خوشامد بر اساس ساعت روز */
export function greeting(): string {
  const h = new Date().getHours();
  if (h >= 5 && h < 12) return "صبح بخیر";
  if (h >= 12 && h < 15) return "ظهر بخیر";
  if (h >= 15 && h < 19) return "عصر بخیر";
  return "شب بخیر";
}

export function escapeHtml(s: string): string {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
