/** اعلان‌های شناور شیشه‌ای */
import { useApp } from "../store";
import { Icon } from "./Icon";
import { faNum } from "../utils/fa";

export function Toasts() {
  const { toasts } = useApp();
  return (
    <div className="toast-stack" role="status" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast glass-strong toast-${t.type}`}>
          <span className={`toast-ico toast-ico-${t.type}`}>
            <Icon
              name={t.type === "error" ? "alert" : t.type === "info" ? "bell" : "check-circle"}
              size={16}
            />
          </span>
          <span className="toast-msg">{faNum(t.msg)}</span>
        </div>
      ))}
    </div>
  );
}
