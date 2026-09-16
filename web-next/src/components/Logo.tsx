/** نشان رسمی ایوان پردیس — حساس به تم (روشن/تاریک) */
import { useApp } from "../store";

export function Logo({
  size = 28,
  wide = false,
  className = "",
}: {
  size?: number;
  wide?: boolean;
  glow?: boolean;
  className?: string;
}) {
  const { theme } = useApp();
  const base = import.meta.env.BASE_URL;
  const file = wide
    ? theme === "dark"
      ? "ivan-pardis-wide-light.png"
      : "ivan-pardis-wide.png"
    : theme === "dark"
      ? "ivan-pardis-light.png"
      : "ivan-pardis.png";
  return (
    <img
      src={`${base}${file}`}
      height={size}
      width={wide ? undefined : size}
      style={wide ? { height: size, width: "auto" } : { width: size, height: size }}
      className={`logo-img ${className}`}
      alt="ایوان پردیس"
      draggable={false}
    />
  );
}
