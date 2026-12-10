/** بنر دائمی قطعی اتصال — داده‌های فعلی حفظ می‌شوند و کاربر خارج نمی‌شود */
import { NETWORK_DOWN_MSG } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";

export function NetBanner() {
  const { netDown, retrying, retryConnection } = useApp();
  if (!netDown) return null;
  return (
    <div className="net-banner" role="alert" aria-live="assertive">
      <Icon name="alert" size={16} />
      <span className="net-banner-msg">{NETWORK_DOWN_MSG}</span>
      <button
        type="button"
        className="net-banner-retry"
        onClick={() => void retryConnection()}
        disabled={retrying}
      >
        {retrying ? "در حال تلاش…" : "تلاش دوباره"}
      </button>
    </div>
  );
}

/** راه‌اندازی ناموفق (سرور در دسترس نبود) — به‌جای صفحهٔ ورود */
export function BootError() {
  const { bootError, netDown, retrying, retryConnection } = useApp();
  return (
    <div className="auth-wrap">
      <div className="auth-card glass-strong boot-error">
        <h1 className="auth-title">اتصال برقرار نیست</h1>
        {!netDown && <p className="auth-sub">{bootError}</p>}
        {netDown && <p className="auth-sub">{NETWORK_DOWN_MSG}</p>}
        <button
          type="button"
          className="btn btn-primary btn-full"
          onClick={() => void retryConnection()}
          disabled={retrying}
        >
          {retrying ? "در حال تلاش…" : "تلاش دوباره"}
        </button>
      </div>
    </div>
  );
}
