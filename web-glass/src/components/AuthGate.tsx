/** دروازه ورود — گلس‌مورفیسم با روش‌های پیامک / رمز / ایمیل / گوگل */
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api, ApiError } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { enNum, faNum } from "../utils/fa";

type Method = "sms" | "email" | "password" | "google";

/** detail سرور وقتی کاربر تازه است و نام ندارد (MSG_NAME_REQUIRED در auth_routes.py) */
const NAME_REQUIRED = "نام کامل الزامی است";

/** Enter فقط وقتی کار می‌کند که دکمهٔ متناظر فعال باشد (بدون تکرار کلید و حین IME) */
function onEnter(enabled: boolean, action: () => void) {
  return (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== "Enter" || e.repeat || e.nativeEvent.isComposing) return;
    e.preventDefault();
    if (enabled) action();
  };
}

export function AuthGate() {
  const { afterLogin, toast, authNotice } = useApp();
  const [methods, setMethods] = useState<Method[]>([]);
  const [tab, setTab] = useState<Method>("sms");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  /* قفل همزمان: state ممکن است بین دو Enter پشت‌سرهم هنوز به‌روز نشده باشد */
  const busyRef = useRef(false);

  // پیامک
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [name, setName] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  /* فقط اولین ورود: سرور بعد از تأیید کد می‌گوید نام لازم است */
  const [needName, setNeedName] = useState(false);
  // ایمیل
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [emailOtp, setEmailOtp] = useState("");
  const [emailSent, setEmailSent] = useState(false);
  // رمز
  const [pwEmail, setPwEmail] = useState("");
  const [pw, setPw] = useState("");

  useEffect(() => {
    api
      .authMethods()
      .then((d) => {
        const m = (Array.isArray(d.methods) ? d.methods : []) as Method[];
        setMethods(m);
        if (m.length && !m.includes("sms")) setTab(m[0]);
      })
      .catch(() => setMethods(["sms"]));
  }, []);

  const run = async (fn: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      /* ApiError.message: detail فارسی سرور یا متن فارسی جایگزین (مثلاً برای 429 / too soon) */
      setError(e instanceof Error && e.message ? e.message : "خطایی رخ داد؛ دوباره تلاش کنید");
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const canSendOtp = !busy && phone.trim().length >= 10;
  const canVerifyOtp = !busy && otp.trim().length >= 4 && (!needName || Boolean(name.trim()));
  const canLoginPw = !busy && Boolean(pwEmail.trim()) && Boolean(pw);
  const canSendEmail = !busy && Boolean(email.trim());
  const canVerifyEmail = !busy && emailOtp.trim().length >= 4;

  const sendOtp = () =>
    run(async () => {
      try {
        await api.smsRequest(enNum(phone.trim()));
      } catch (e) {
        /* کد قبلی تازه فرستاده شده؛ کاربر را به مرحلهٔ ورود کد ببر */
        if (e instanceof ApiError && e.status === 429 && /too soon/i.test(e.detail)) setOtpSent(true);
        throw e;
      }
      setOtpSent(true);
      toast("کد ورود پیامک شد", "info");
    });

  const verifyOtp = () =>
    run(async () => {
      try {
        await api.smsVerify(enNum(phone.trim()), enNum(otp.trim()), needName ? name.trim() || null : null);
      } catch (e) {
        /* کد درست است ولی حساب تازه است: فیلد نام را نشان بده؛ کد هنوز معتبر است */
        if (e instanceof ApiError && e.status === 400 && e.detail === NAME_REQUIRED) {
          setNeedName(true);
          return;
        }
        throw e;
      }
      await afterLogin();
    });

  const sendEmail = () =>
    run(async () => {
      await api.emailRequest(email.trim(), username.trim() || null);
      setEmailSent(true);
      toast("کد ورود ایمیل شد", "info");
    });

  const verifyEmail = () =>
    run(async () => {
      await api.emailVerify(email.trim(), emailOtp.trim());
      await afterLogin();
    });

  const loginPw = () =>
    run(async () => {
      await api.passwordLogin(pwEmail.trim(), pw);
      await afterLogin();
    });

  const tabs: { id: Method; label: string; icon: "phone" | "mail" | "lock" | "key" }[] = [
    { id: "sms", label: "پیامک", icon: "phone" },
    { id: "password", label: "رمز عبور", icon: "lock" },
    { id: "email", label: "ایمیل", icon: "mail" },
  ];

  return (
    <div className="auth-wrap">
      <div className="auth-card glass-strong">
        <div className="auth-brand">
          <span className="auth-logo" aria-hidden="true">
            <Logo size={64} glow />
          </span>
          <h1 className="auth-title">آینوشن</h1>
          <p className="auth-sub">فضای کاری هوشمند شما — وظایف، تیم و دستیار هوش مصنوعی</p>
        </div>

        {authNotice && !error && (
          <p className="auth-notice" role="status">
            <Icon name="alert" size={15} />
            {authNotice}
          </p>
        )}

        {methods.length > 1 && (
          <div className="auth-tabs" role="tablist">
            {tabs
              .filter((t) => methods.includes(t.id))
              .map((t) => (
                <button
                  key={t.id}
                  role="tab"
                  aria-selected={tab === t.id}
                  className={`auth-tab ${tab === t.id ? "active" : ""}`}
                  onClick={() => {
                    setTab(t.id);
                    setError("");
                  }}
                >
                  <Icon name={t.icon} size={15} />
                  {t.label}
                </button>
              ))}
          </div>
        )}

        {methods.includes("google") && (
          <a href="/api/auth/google" className="btn btn-glass btn-full auth-google">
            <Icon name="key" size={16} />
            ورود با حساب گوگل
          </a>
        )}

        {tab === "sms" && methods.includes("sms") && (
          <div className="auth-form">
            {!otpSent ? (
              <>
                <label className="field">
                  <span className="field-label">شماره موبایل</span>
                  <input
                    className="input"
                    type="tel"
                    inputMode="tel"
                    placeholder="مثلاً ۰۹۱۲۳۴۵۶۷۸۹"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    onKeyDown={onEnter(canSendOtp, () => void sendOtp())}
                    autoFocus
                  />
                </label>
                <button
                  className="btn btn-primary btn-full"
                  disabled={!canSendOtp}
                  onClick={() => void sendOtp()}
                >
                  {busy ? "در حال ارسال…" : "ارسال کد ورود"}
                </button>
              </>
            ) : (
              <>
                <p className="auth-sent">کد ورود به {faNum(phone)} پیامک شد</p>
                <label className="field">
                  <span className="field-label">کد ورود</span>
                  <input
                    className="input input-otp"
                    type="text"
                    inputMode="numeric"
                    placeholder="•••••"
                    maxLength={12}
                    value={otp}
                    onChange={(e) => setOtp(e.target.value)}
                    onKeyDown={onEnter(canVerifyOtp, () => void verifyOtp())}
                    autoFocus
                  />
                </label>
                {needName && (
                  <>
                    <p className="auth-sent" role="status">
                      اولین ورود شماست؛ نام و نام خانوادگی خود را وارد کنید.
                    </p>
                    <label className="field">
                      <span className="field-label">نام و نام خانوادگی</span>
                      <input
                        className="input"
                        type="text"
                        placeholder="نام شما"
                        maxLength={120}
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        onKeyDown={onEnter(canVerifyOtp, () => void verifyOtp())}
                        autoFocus
                      />
                    </label>
                  </>
                )}
                <button
                  className="btn btn-primary btn-full"
                  disabled={!canVerifyOtp}
                  onClick={() => void verifyOtp()}
                >
                  {busy ? "در حال بررسی…" : "ورود به آینوشن"}
                </button>
                <button
                  className="btn btn-ghost btn-full"
                  disabled={busy}
                  onClick={() => {
                    setOtpSent(false);
                    setOtp("");
                    setNeedName(false);
                    setName("");
                    setError("");
                  }}
                >
                  تغییر شماره موبایل
                </button>
              </>
            )}
          </div>
        )}

        {tab === "password" && methods.includes("password") && (
          <div className="auth-form">
            <label className="field">
              <span className="field-label">ایمیل</span>
              <input
                className="input"
                type="email"
                dir="ltr"
                placeholder="you@company.ir"
                value={pwEmail}
                onChange={(e) => setPwEmail(e.target.value)}
              />
            </label>
            <label className="field">
              <span className="field-label">رمز عبور</span>
              <input
                className="input"
                type="password"
                dir="ltr"
                placeholder="••••••••"
                value={pw}
                onChange={(e) => setPw(e.target.value)}
                onKeyDown={onEnter(canLoginPw, () => void loginPw())}
              />
            </label>
            <button
              className="btn btn-primary btn-full"
              disabled={!canLoginPw}
              onClick={() => void loginPw()}
            >
              {busy ? "در حال ورود…" : "ورود"}
            </button>
          </div>
        )}

        {tab === "email" && methods.includes("email") && (
          <div className="auth-form">
            {!emailSent ? (
              <>
                <label className="field">
                  <span className="field-label">ایمیل</span>
                  <input
                    className="input"
                    type="email"
                    dir="ltr"
                    placeholder="you@company.ir"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span className="field-label">نام کاربری (اختیاری)</span>
                  <input
                    className="input"
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </label>
                <button
                  className="btn btn-primary btn-full"
                  disabled={!canSendEmail}
                  onClick={() => void sendEmail()}
                >
                  {busy ? "در حال ارسال…" : "ارسال کد ورود"}
                </button>
              </>
            ) : (
              <>
                <p className="auth-sent">کد ورود به {email} ارسال شد</p>
                <label className="field">
                  <span className="field-label">کد ورود</span>
                  <input
                    className="input input-otp"
                    type="text"
                    inputMode="numeric"
                    maxLength={8}
                    value={emailOtp}
                    onChange={(e) => setEmailOtp(e.target.value)}
                    onKeyDown={onEnter(canVerifyEmail, () => void verifyEmail())}
                    autoFocus
                  />
                </label>
                <button
                  className="btn btn-primary btn-full"
                  disabled={!canVerifyEmail}
                  onClick={() => void verifyEmail()}
                >
                  {busy ? "در حال بررسی…" : "ورود به آینوشن"}
                </button>
              </>
            )}
          </div>
        )}

        {error && (
          <p className="auth-error" role="alert">
            <Icon name="alert" size={15} />
            {faNum(error)}
          </p>
        )}
      </div>
      <p className="auth-foot">آینوشن · فضای کاری یکپارچه تیم شما</p>
    </div>
  );
}
